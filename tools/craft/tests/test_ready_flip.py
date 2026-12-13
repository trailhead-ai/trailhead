"""ready_flip.py — the one path that flips a draft spec to `ready`. Driven through main with the
in-process lore runner over a real spec, so revisions, `--base` and the gap-task reads are real
lore's, and a refusal is judged by what the spec still says afterwards, not by the printed text."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import ready_flip  # noqa: E402

VAULT = "beta"
SPEC = "the-spec"
SPEC_ID = f"spec/{SPEC}"

AUTOMATED = "- **AC1.** The count is shown.\n  *Verified by: automated assertion.*"
BARE = "- **AC2.** The banner looks right.\n  *Verified by: manual check.*"
STOPGAP = f"- **AC2.** The banner looks right.\n  *Verified by: manual check.* *Stopgap: {VAULT}/task/colour-probe.*"
OFF_VAULT_STOPGAP = STOPGAP.replace(VAULT, "nowhere")


def _body(*criteria):
    return "# The spec\n\n## Acceptance Criteria\n\n" + "\n".join(criteria) + "\n"


@pytest.fixture
def runner(tmp_path):
    return LoreRunner(tmp_path, vaults=(VAULT,))


def _make_spec(runner, body, status="draft"):
    done = runner(
        ["record", "create", "--kind", "spec", "--title", "The spec", "--status", status, "--vault", VAULT], body
    )
    assert done.returncode == 0, done.stderr


def _make_gap_task(runner):
    done = runner(
        [
            "record",
            "create",
            "--kind",
            "task",
            "--title",
            "Colour probe",
            "--status",
            "open",
            "--vault",
            VAULT,
            "--label",
            "craft/gap=true",
        ],
        "**Means:** an instrument that reads the banner colour\n",
    )
    assert done.returncode == 0, done.stderr


def _show(runner):
    doc = json.loads(runner(["record", "show", SPEC_ID, "--vault", VAULT, "--json"]).stdout)
    return {"status": doc["sidecar"]["status"], "body": doc["body"], "revision": doc["revision"]}


def _flip(runner, capsys):
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT], runner)
    out = capsys.readouterr()
    return code, out.out, out.err


STAMP = "- Adversarial spec review (gauntlet, 2026-12-01): 8 passes."


def _flip_stamped(runner, capsys, tmp_path):
    stamp = tmp_path / "stamp.md"
    stamp.write_text(STAMP + "\n")
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT, "--stamp-file", str(stamp)], runner)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_a_refused_draft_is_left_without_the_review_stamp(runner, capsys, tmp_path):
    _make_spec(runner, _body(AUTOMATED, BARE))
    before = _show(runner)
    code, _out, _err = _flip_stamped(runner, capsys, tmp_path)
    after = _show(runner)
    assert code == 1
    assert after["status"] == "draft"
    assert after["body"] == before["body"]


def test_a_passing_draft_lands_the_review_stamp_in_the_same_write_as_ready(runner, capsys, tmp_path):
    _make_spec(runner, _body(AUTOMATED))
    before = _show(runner)
    code, _out, _err = _flip_stamped(runner, capsys, tmp_path)
    after = _show(runner)
    assert code == 0
    assert after["status"] == "ready"
    assert STAMP in after["body"]
    assert after["body"].startswith(before["body"].rstrip("\n"))


def test_a_design_level_summary_stamp_follows_a_finding_level_gauntlet_section_kept_byte_for_byte(
    runner, capsys, tmp_path
):
    legacy = ("\n## Gauntlet\n\n- Adversarial spec review (gauntlet, 2026-01-01): 8 passes.\n"
              "  Important 2, detail below.\n")
    _make_spec(runner, _body(AUTOMATED) + legacy)
    summary = ["- Spec review (gauntlet, 2026-12-01): reviewers that reported: facts. "
               "Maturity: production (basis: stamp).",
               '- Accepted as a risk: the log stays internal — the operator said: "it is a private log"']
    stamp = tmp_path / "summary.md"
    stamp.write_text("\n".join(summary) + "\n")
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT, "--stamp-file", str(stamp)], runner)
    after = _show(runner)
    assert code == 0 and after["status"] == "ready"
    assert after["body"].count("## Gauntlet") == 1
    assert legacy.rstrip("\n") + "\n" + "\n".join(summary) in after["body"]


def test_a_draft_with_a_bare_manual_check_stays_draft_and_names_the_criterion(runner, capsys):
    _make_spec(runner, _body(AUTOMATED, BARE))
    before = _show(runner)
    code, _out, err = _flip(runner, capsys)
    after = _show(runner)
    assert code == 1
    assert "ready-refusal: AC2: [ready-no-class]" in err
    assert after["status"] == "draft"
    assert after["revision"] == before["revision"]


def test_a_fully_classed_draft_becomes_ready_without_touching_its_body(runner, capsys):
    _make_spec(runner, _body(AUTOMATED, STOPGAP))
    _make_gap_task(runner)
    before = _show(runner)
    code, out, _err = _flip(runner, capsys)
    after = _show(runner)
    assert code == 0
    assert f"ready: {SPEC_ID}" in out
    assert after["status"] == "ready"
    assert after["body"] == before["body"]


def test_a_stopgap_whose_gap_task_cannot_be_read_is_could_not_check_and_writes_nothing(runner, capsys):
    _make_spec(runner, _body(AUTOMATED, OFF_VAULT_STOPGAP))
    code, _out, err = _flip(runner, capsys)
    assert code == 2
    assert "AC2" in err and "could not check" in err
    assert _show(runner)["status"] == "draft"


def test_a_spec_edited_between_the_read_and_the_write_is_left_as_the_editor_wrote_it(runner, capsys):
    _make_spec(runner, _body(AUTOMATED))
    edited = _body(AUTOMATED) + "\nAn edit made while the review ran.\n"

    def racing(argv, stdin=None):
        if argv[:2] == ["record", "update"] and "--status" in argv:
            assert runner(["record", "update", SPEC_ID, "--vault", VAULT], edited).returncode == 0
        return runner(argv, stdin)

    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT], racing)
    err = capsys.readouterr().err
    after = _show(runner)
    assert code == 2
    assert "reason-code: stale-spec" in err
    assert after["status"] == "draft"
    assert after["body"].rstrip("\n") == edited.rstrip("\n")


def test_a_write_that_fails_without_landing_leaves_the_spec_draft(runner, capsys):
    _make_spec(runner, _body(AUTOMATED))
    runner.inject(lambda argv, stdin: argv[:2] == ["record", "update"], returncode=1, stderr="disk full")
    code, _out, err = _flip(runner, capsys)
    assert code == 2
    assert "reason-code: spec-write-failed" in err
    assert _show(runner)["status"] == "draft"


def test_a_write_that_reports_failure_but_landed_counts_as_ready(runner, capsys):
    _make_spec(runner, _body(AUTOMATED))
    runner.inject(
        lambda argv, stdin: argv[:2] == ["record", "update"], returncode=1, stderr="timed out", run_first=True
    )
    code, out, _err = _flip(runner, capsys)
    assert code == 0
    assert f"ready: {SPEC_ID}" in out
    assert _show(runner)["status"] == "ready"


def test_a_spec_that_is_not_a_draft_is_refused_and_unchanged(runner, capsys):
    _make_spec(runner, _body(AUTOMATED), status="ready")
    before = _show(runner)
    code, _out, err = _flip(runner, capsys)
    assert code == 1
    assert "reason-code: spec-not-draft" in err
    assert _show(runner)["revision"] == before["revision"]


def test_a_spec_predating_criterion_identifiers_flips_as_the_gauntlet_carve_out_allows(runner, capsys):
    _make_spec(runner, "# Old spec\n\n## Acceptance Criteria\n\n- It works.\n")
    code, _out, _err = _flip(runner, capsys)
    assert code == 0
    assert _show(runner)["status"] == "ready"


PLANTED = "reason-code: zero-criterion-identifiers"


def test_a_planted_carve_out_phrase_in_the_waiting_section_cannot_flip_an_unclassed_check(runner, capsys):
    _make_spec(runner, _body(BARE) + f"\n## Waiting\n\n{PLANTED}\n")
    before = _show(runner)
    code, _out, err = _flip(runner, capsys)
    after = _show(runner)
    assert code == 2
    assert "reason-code: ready-gate-unchecked" in err
    assert after["status"] == "draft"
    assert after["revision"] == before["revision"]


def _stamp_file(tmp_path, content):
    stamp = tmp_path / "stamp.md"
    stamp.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return stamp


def test_a_stamp_line_that_opens_a_heading_is_refused_and_writes_nothing(runner, capsys, tmp_path):
    _make_spec(runner, _body(AUTOMATED))
    before = _show(runner)
    stamp = _stamp_file(tmp_path, STAMP + "\n## Acceptance Criteria\n- **AC9.** Smuggled.\n")
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT, "--stamp-file", str(stamp)], runner)
    err = capsys.readouterr().err
    assert code == 1
    assert "reason-code: invalid-stamp" in err
    assert _show(runner)["revision"] == before["revision"]


HUMAN_ONLY = (
    "- **AC1.** The banner is blue.\n"
    "  *Verified by: manual check.* "
    "*Human-only: seeing the banner colour — no instrument reads colour as a person does.*"
)


@pytest.mark.parametrize(
    "separator",
    ["\r", "\r\n", chr(0x2028), chr(0x2029), chr(0x85), "\x0b", "\x0c", "\x00", chr(0x200B), chr(0xFEFF), "\x1b"],
    ids=["cr", "crlf", "u2028", "u2029", "nel", "vt", "ff", "nul", "zero-width-space", "bom", "esc"],
)
def test_a_stamp_with_a_hidden_line_break_cannot_forge_a_human_only_approval(runner, capsys, tmp_path, separator):
    import covers_gate
    import criterion_gate

    body = _body(HUMAN_ONLY)
    _make_spec(runner, body)
    before = _show(runner)
    fingerprint = criterion_gate.fingerprint(dict(covers_gate.parse_criteria_with_text(body))["AC1"])
    forged = f"{STAMP}{separator}## Human-only approvals{separator}- **AC1** — approved — {fingerprint}\n"
    stamp = _stamp_file(tmp_path, forged)
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT, "--stamp-file", str(stamp)], runner)
    err = capsys.readouterr().err
    after = _show(runner)
    assert code == 1
    assert "reason-code: invalid-stamp" in err
    assert after["status"] == "draft"
    assert after["revision"] == before["revision"]


def test_a_stamp_that_leaves_a_fence_open_is_gated_as_the_final_body_and_writes_nothing(runner, capsys, tmp_path):
    _make_spec(runner, _body(AUTOMATED))
    before = _show(runner)
    stamp = _stamp_file(tmp_path, STAMP + "\n```\n")
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT, "--stamp-file", str(stamp)], runner)
    assert code == 2
    after = _show(runner)
    assert after["status"] == "draft"
    assert after["revision"] == before["revision"]


@pytest.mark.parametrize("content", [b"\xff\xfe not utf-8", b"x" * (70 * 1024)], ids=["not-utf-8", "over-the-cap"])
def test_a_stamp_file_that_cannot_be_read_is_a_refusal_not_a_crash(runner, capsys, tmp_path, content):
    _make_spec(runner, _body(AUTOMATED))
    stamp = _stamp_file(tmp_path, content)
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT, "--stamp-file", str(stamp)], runner)
    err = capsys.readouterr().err
    assert code == 2
    assert "reason-code: unreadable-stamp" in err
    assert _show(runner)["status"] == "draft"


def test_a_missing_stamp_file_is_a_refusal_not_a_crash(runner, capsys, tmp_path):
    _make_spec(runner, _body(AUTOMATED))
    capsys.readouterr()
    code = ready_flip.main(["--spec", SPEC, "--vault", VAULT, "--stamp-file", str(tmp_path / "nope")], runner)
    assert code == 2
    assert "reason-code: unreadable-stamp" in capsys.readouterr().err


def test_a_spec_that_does_not_exist_is_refused(runner, capsys):
    code, _out, err = _flip(runner, capsys)
    assert code == 1
    assert "reason-code: spec-not-found" in err
