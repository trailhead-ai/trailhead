"""human_only.py approve — writes the operator's approval of human-only criteria onto a draft
spec. The writer is driven through main with the in-process lore runner over a real spec, so
revisions and --base are real lore's, and what it wrote is judged by the real ready gate
(criterion_gate.py --ready), not by a restated line format."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner, seam_env

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
HUMAN_ONLY = SCRIPTS / "human_only.py"
GATE = SCRIPTS / "criterion_gate.py"

sys.path.insert(0, str(SCRIPTS))
import covers_gate  # noqa: E402
import criterion_gate  # noqa: E402
import human_only  # noqa: E402

VAULT = "beta"
SPEC = "the-spec"
SPEC_ID = f"spec/{SPEC}"

BANNER = (
    "- **AC7.** The banner is blue.\n"
    "  *Verified by: manual check.* "
    "*Human-only: seeing the banner colour — no instrument reads colour as a person does.*"
)
CHIME = (
    "- **AC9.** The chime sounds.\n"
    "  *Verified by: manual check.* *Human-only: hearing the chime — no instrument hears as a person does.*"
)
AUTOMATED = "- **AC3.** The count is shown.\n  *Verified by: automated assertion.*"
STOPGAP = "- **AC4.** The probe reads it.\n  *Verified by: manual check.* *Stopgap: beta/task/some-gap.*"
PLAIN = "- **AC5.** Something is checked.\n  *Verified by: manual check.*"


def _body(*criteria, tail=""):
    return "# The spec\n\n## Acceptance Criteria\n\n" + "\n".join(criteria) + "\n" + tail


@pytest.fixture
def runner(tmp_path):
    return LoreRunner(tmp_path, vaults=(VAULT,))


def _make(runner, body, status="draft"):
    done = runner(
        ["record", "create", "--kind", "spec", "--title", "The spec", "--status", status, "--vault", VAULT], body
    )
    assert done.returncode == 0, done.stderr


def _show(runner):
    return json.loads(runner(["record", "show", SPEC_ID, "--vault", VAULT, "--json"]).stdout)


def _replace(runner, body):
    assert runner(["record", "update", SPEC_ID, "--vault", VAULT], body).returncode == 0


def _shown(runner, ids):
    """`ACn=<fingerprint>` for each id, as the criterion's text reads in the spec right now."""
    texts = dict(covers_gate.parse_criteria_with_text(_show(runner)["body"]))
    return ",".join(f"{i}={criterion_gate.fingerprint(texts[i])}" for i in ids.split(","))


def _approve(runner, capsys, tmp_path, criteria, reply, *, vault=VAULT, shown=None, raw=False):
    path = tmp_path / "reply.txt"
    path.write_text(reply, encoding="utf-8")
    if not raw:
        criteria = shown if shown is not None else _shown(runner, criteria)
    capsys.readouterr()
    code = human_only.main(
        ["approve", "--spec", SPEC, "--vault", vault, "--criteria", criteria, "--reply", str(path)], runner
    )
    out = capsys.readouterr()
    return code, out.out, out.err


def _gate(body, tmp_path):
    return subprocess.run([sys.executable, str(GATE), "--ready"], input=body, capture_output=True, text=True, env=None)


def test_an_approval_it_writes_is_accepted_by_the_ready_gate_until_the_criterion_is_reworded(runner, capsys, tmp_path):
    _make(runner, _body(BANNER))
    assert _gate(_show(runner)["body"], tmp_path).returncode == 1
    code, out, err = _approve(runner, capsys, tmp_path, "AC7", "approve AC7")
    assert code == 0, err
    approved = _gate(_show(runner)["body"], tmp_path)
    assert (approved.returncode, approved.stdout.strip()) == (0, "AC7: manual-check [human-only]"), approved.stderr
    _replace(runner, _show(runner)["body"].replace("The banner is blue.", "The banner is green."))
    reworded = _gate(_show(runner)["body"], tmp_path)
    assert reworded.returncode == 1 and "ready-human-only-stale-approval" in reworded.stderr


def test_a_reply_naming_one_criterion_approves_only_that_one_and_prints_the_other_as_left(runner, capsys, tmp_path):
    _make(runner, _body(BANNER, CHIME))
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", "approve AC7")
    assert code == 0, err
    assert out.splitlines() == ["approved: AC7", "left unapproved: AC9"]
    gate = _gate(_show(runner)["body"], tmp_path)
    assert "AC9: [ready-human-only-unapproved]" in gate.stderr and "AC7:" not in gate.stderr


@pytest.mark.parametrize(
    "reply",
    [
        "AC17 is fine",
        "ac70 and AC77",
        "approve AC",
        "yes to everything",
        "AC7",
        "go",
        "AC7 is fine, AC9 too",
        "approve AC17",
        "Yes, I approve AC7.",
        "do not approve AC7",
        "do *not* approve AC7",
        "I refuse to approve AC7",
        "no. approve AC7",
        "To approve AC7, reply approve AC7.",
        "Approve AC7? No.",
        "I would not, on reflection, approve AC7",
        "do not, approve AC7",
        "approve AC7, not AC9",
        "approve AC7 as written",
        "approve AC7. Actually, I do not approve AC7.",
        "this all looks fine to me, go ahead",
        "approve AC8",
    ],
)
def test_a_reply_with_no_line_that_is_exactly_the_approve_form_writes_nothing(runner, capsys, tmp_path, reply):
    _make(runner, _body(BANNER, CHIME))
    revision = _show(runner)["revision"]
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", reply)
    assert code == 1 and "reason-code: reply-names-no-criterion" in err
    assert out.splitlines() == ["left unapproved: AC7", "left unapproved: AC9"]
    assert _show(runner)["revision"] == revision


@pytest.mark.parametrize(
    "reply",
    [
        "approve AC7\nAC9 is a bare mention.",
        "I do not approve AC9\n  Approve ac7.  ",
        "AC9? Not yet.\nAPPROVE AC7!",
        "approve AC7,   AC11",
        "approve AC7 and AC11;",
        "looks right to me\napprove AC7\nAC9 I will not approve",
    ],
)
def test_only_a_criterion_on_an_exact_approve_line_is_approved_and_the_rest_are_left(runner, capsys, tmp_path, reply):
    _make(runner, _body(BANNER, CHIME))
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", reply)
    assert code == 0, err
    assert out.splitlines() == ["approved: AC7", "left unapproved: AC9"]


def test_an_exact_line_after_the_criterion_was_reworded_is_refused_as_stale_and_writes_nothing(
    runner, capsys, tmp_path
):
    _make(runner, _body(BANNER, CHIME))
    shown = _shown(runner, "AC7,AC9")
    _replace(runner, _show(runner)["body"].replace("The banner is blue.", "The banner is green."))
    revision = _show(runner)["revision"]
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", "approve AC7", shown=shown)
    assert code == 1 and "reason-code: stale-criterion" in err
    assert _show(runner)["revision"] == revision


@pytest.mark.parametrize(
    "reply",
    ["approve AC7, AC9", "Approve AC7 and AC9.", "approve AC7, and AC9", "approve AC9\napprove AC7"],
)
def test_an_approve_line_may_list_several_criteria(runner, capsys, tmp_path, reply):
    _make(runner, _body(BANNER, CHIME))
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", reply)
    assert code == 0, err
    assert sorted(out.splitlines()) == ["approved: AC7", "approved: AC9"]


def test_a_criterion_whose_id_prefixes_a_longer_id_the_reply_names_is_left_unapproved(runner, capsys, tmp_path):
    _make(runner, _body(BANNER.replace("AC7", "AC1"), BANNER))
    code, out, err = _approve(runner, capsys, tmp_path, "AC1,AC7", "approve AC17\napprove AC7")
    assert code == 0 and out.splitlines() == ["approved: AC7", "left unapproved: AC1"], err


@pytest.mark.parametrize(
    "criteria,body_criteria",
    [("AC3", [AUTOMATED]), ("AC4", [STOPGAP]), ("AC5", [PLAIN]), ("AC8", [BANNER])],
    ids=["automated", "stopgap", "no-class", "undeclared"],
)
def test_approve_refuses_a_criterion_with_no_human_only_qualifier_and_writes_nothing(
    runner, capsys, tmp_path, criteria, body_criteria
):
    _make(runner, _body(*body_criteria))
    revision = _show(runner)["revision"]
    shown = f"{criteria}={HEX}" if criteria == "AC8" else None
    code, out, err = _approve(runner, capsys, tmp_path, criteria, f"approve {criteria}", shown=shown)
    assert code == 1 and "reason-code: not-human-only" in err
    assert _show(runner)["revision"] == revision


def test_approve_on_a_spec_that_is_not_a_draft_is_refused_and_writes_nothing(runner, capsys, tmp_path):
    _make(runner, _body(BANNER), status="ready")
    revision = _show(runner)["revision"]
    code, out, err = _approve(runner, capsys, tmp_path, "AC7", "approve AC7")
    assert code == 1 and "reason-code: spec-not-draft" in err
    assert _show(runner)["revision"] == revision


def test_a_spec_changed_between_the_read_and_the_write_is_refused_not_overwritten(runner, capsys, tmp_path):
    _make(runner, _body(BANNER))
    rival = _show(runner)["body"] + "\nA rival edit.\n"
    fired = []

    def racing(argv, stdin=None):
        if argv[:2] == ["record", "update"] and not fired:
            fired.append(True)
            _replace(runner, rival)
        return runner(argv, stdin)

    code, out, err = _approve(racing, capsys, tmp_path, "AC7", "approve AC7")
    assert code == 2 and "reason-code: stale-spec" in err
    assert _show(runner)["body"] == rival


def test_approving_again_after_a_reword_replaces_the_old_line_and_the_gate_accepts_it(runner, capsys, tmp_path):
    _make(runner, _body(BANNER))
    _approve(runner, capsys, tmp_path, "AC7", "approve AC7")
    _replace(runner, _show(runner)["body"].replace("The banner is blue.", "The banner is green."))
    code, out, err = _approve(runner, capsys, tmp_path, "AC7", "approve AC7")
    assert code == 0, err
    body = _show(runner)["body"]
    assert body.count("- **AC7** — approved — ") == 1
    assert _gate(body, tmp_path).returncode == 0


def test_approving_a_criterion_whose_approval_is_current_writes_nothing(runner, capsys, tmp_path):
    _make(runner, _body(BANNER))
    _approve(runner, capsys, tmp_path, "AC7", "approve AC7")
    runner.calls.clear()
    code, out, err = _approve(runner, capsys, tmp_path, "AC7", "approve AC7")
    assert (code, out.strip()) == (0, "approved: AC7")
    assert [argv for argv, _ in runner.calls if argv[:2] == ["record", "update"]] == []


HEX = "a" * 64


@pytest.mark.parametrize(
    "criteria",
    ["", "AC7", "AC7=abc", f"ac7={HEX}", f"AC0={HEX}", f"AC7={HEX};AC9={HEX}", f"AC7={HEX},", f"AC7={HEX} AC9={HEX}"],
)
def test_a_criteria_argument_that_is_not_a_list_of_id_fingerprint_pairs_never_reaches_lore(
    runner, capsys, tmp_path, criteria
):
    _make(runner, _body(BANNER))
    before = len(runner.calls)
    code, out, err = _approve(runner, capsys, tmp_path, criteria, "approve AC7", raw=True)
    assert code == 1 and "reason-code: invalid-arguments" in err
    assert len(runner.calls) == before


def test_a_criterion_reworded_after_the_operator_saw_it_is_refused_whole_and_writes_nothing(runner, capsys, tmp_path):
    _make(runner, _body(BANNER, CHIME))
    shown = _shown(runner, "AC7,AC9")
    _replace(runner, _show(runner)["body"].replace("The banner is blue.", "The banner is green."))
    revision = _show(runner)["revision"]
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", "approve AC7\napprove AC9", shown=shown)
    assert code == 1 and "reason-code: stale-criterion" in err
    assert out == ""
    assert _show(runner)["revision"] == revision


def test_a_criterion_the_reply_does_not_approve_but_was_reworded_still_refuses_the_call(runner, capsys, tmp_path):
    _make(runner, _body(BANNER, CHIME))
    shown = _shown(runner, "AC7,AC9")
    _replace(runner, _show(runner)["body"].replace("The chime sounds.", "The chime is silent."))
    revision = _show(runner)["revision"]
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", "approve AC7", shown=shown)
    assert code == 1 and "reason-code: stale-criterion" in err
    assert _show(runner)["revision"] == revision


def test_the_fingerprints_the_fingerprint_command_prints_are_the_ones_approve_accepts(runner, capsys, tmp_path):
    _make(runner, _body(BANNER, CHIME))
    capsys.readouterr()
    code = human_only.main(["fingerprint", "--spec", SPEC, "--vault", VAULT, "--criteria", "AC7,AC9"], runner)
    shown = capsys.readouterr().out.strip()
    assert code == 0
    code, out, err = _approve(runner, capsys, tmp_path, "AC7,AC9", "approve AC7, AC9", shown=shown)
    assert code == 0, err
    assert _gate(_show(runner)["body"], tmp_path).returncode == 0


def test_the_fingerprint_command_names_a_criterion_the_spec_does_not_have(runner, capsys):
    _make(runner, _body(BANNER))
    capsys.readouterr()
    code = human_only.main(["fingerprint", "--spec", SPEC, "--vault", VAULT, "--criteria", "AC7,AC8"], runner)
    out = capsys.readouterr()
    assert code == 1 and "reason-code: unknown-criterion" in out.err and out.out == ""


def test_a_reply_file_that_cannot_be_read_writes_nothing(runner, capsys, tmp_path):
    _make(runner, _body(BANNER))
    revision = _show(runner)["revision"]
    code = human_only.main(
        [
            "approve",
            "--spec",
            SPEC,
            "--vault",
            VAULT,
            "--criteria",
            _shown(runner, "AC7"),
            "--reply",
            str(tmp_path / "missing.txt"),
        ],
        runner,
    )
    assert code == 2 and _show(runner)["revision"] == revision


def test_the_approve_command_writes_the_approval_through_the_real_lore(runner, tmp_path):
    _make(runner, _body(BANNER))
    reply = tmp_path / "reply.txt"
    reply.write_text("approve AC7", encoding="utf-8")
    done = subprocess.run(
        [
            sys.executable,
            str(HUMAN_ONLY),
            "approve",
            "--spec",
            SPEC,
            "--vault",
            VAULT,
            "--criteria",
            _shown(runner, "AC7"),
            "--reply",
            str(reply),
        ],
        capture_output=True,
        text=True,
        env=seam_env(runner, tmp_path),
    )
    assert (done.returncode, done.stdout.strip()) == (0, "approved: AC7"), done.stderr
    assert _gate(_show(runner)["body"], tmp_path).returncode == 0
