"""spec_parts.py: each slice step reads only the parts of a spec it decides on.

Every test drives the script's `main` with an in-process `LoreRunner` over a real vault, so each read goes
through real lore. No command here writes a record: tests that say so compare each record's revision before and
after.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import gauntlet_settle  # noqa: E402
import gauntlet_writeplan as gw  # noqa: E402
import found_work  # noqa: E402
import spec_parts as sp  # noqa: E402

CRITERIA = {
    "AC1": "First thing works. *Verified by: automated assertion.*",
    "AC2": "Second thing works. *Verified by: manual check.*",
    "AC3": "Third thing works. *Verified by: automated assertion.*",
}

ENTRY = """- **F1.** A deferred cleanup
  - status: open
  - what: a helper is duplicated
  - where: `a.py`
  - found: while building the first slice
"""


def spec_body(criteria=None, ledger=None, gauntlet=None, questions=None, followups=None, waiting=None):
    criteria = CRITERIA if criteria is None else criteria
    out = "# The spec\n\n## Acceptance Criteria\n\n"
    out += "".join(f"- **{cid}.** {text}\n" for cid, text in criteria.items())
    if questions:
        out += f"\n## Open Questions\n\n{questions}\n"
    if gauntlet:
        out += f"\n## Gauntlet\n\n{gauntlet}\n"
    if ledger is not None:
        out += "\n## Slices\n\n" + "".join(f"{line}\n" for line in ledger)
    if followups:
        out += f"\n## Follow-ups\n\n{followups}"
    if waiting:
        out += f"\n## Waiting\n\n{waiting}"
    return out


def seed_spec(lore, name, body, status="ready"):
    done = lore(["record", "create", "--kind", "spec", "--title", name, "--status", status], body)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == f"spec/{name}"
    return f"spec/{name}"


def seed_task(lore, title, body, status, spec, labels=("craft/slice-parent=",), parent=None):
    argv = ["record", "create", "--kind", "task", "--title", title, "--status", status, "--related", f"spec={spec}"]
    for label in labels:
        argv += ["--label", label]
    done = lore(argv, body)
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()[0]


def seed_done_slice(lore, spec, title="first slice", covers="AC1", claim="you can do the first thing."):
    body = f"**Value claim:** {claim}\n\n**Covers:** {covers}\n"
    return seed_task(lore, title, body, "done", spec)


def revisions(lore, ids):
    """Each record's revision and sidecar (status, labels, links, update time), so a write to a label or a
    status shows as a change as a body write does."""
    out = {}
    for record_id in ids:
        shown = lore(["record", "show", "--json", record_id])
        assert shown.returncode == 0, shown.stderr
        doc = json.loads(shown.stdout)
        out[record_id] = (doc["revision"], doc["sidecar"])
    return out


def run(lore, capsys, *argv):
    rc = sp.main(list(argv), runner=lore)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def code_of(err):
    lines = [line for line in err.splitlines() if "reason-code:" in line]
    assert lines, err
    return lines[-1].split("reason-code:")[1].strip()


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


@pytest.mark.parametrize(
    ("ids", "expected"),
    [
        ("AC2", "AC2: Second thing works.\n"),
        ("AC3,AC1", "AC3: Third thing works.\nAC1: First thing works.\n"),
    ],
    ids=["one", "many-in-the-order-asked"],
)
def test_criteria_prints_each_requested_criterion_by_number(ids, expected, lore, capsys):
    seed_spec(lore, "the-spec", spec_body())
    rc, out, err = run(lore, capsys, "criteria", "--spec", "the-spec", "--ids", ids)
    assert (rc, out) == (0, expected), err


@pytest.mark.parametrize("ids", ["AC9", "AC1,AC9"], ids=["only-absent", "one-of-many-absent"])
def test_criteria_refuses_an_id_the_spec_does_not_hold_and_prints_nothing(ids, lore, capsys):
    seed_spec(lore, "the-spec", spec_body())
    rc, out, err = run(lore, capsys, "criteria", "--spec", "the-spec", "--ids", ids)
    assert (rc, out, code_of(err)) == (1, "", "criterion-not-found")
    assert "AC9" in err


def test_section_prints_the_named_section_alone(lore, capsys):
    seed_spec(lore, "the-spec", spec_body(questions="Is it fast?", gauntlet="long gauntlet text"))
    rc, out, err = run(lore, capsys, "section", "--spec", "the-spec", "--name", "Open Questions")
    assert (rc, out) == (0, "## Open Questions\n\nIs it fast?\n"), err


def test_section_prints_the_decisions_list_a_confirmed_write_left_with_the_operators_decision_added(
    lore, capsys, tmp_path
):
    body = spec_body(questions="Is it fast?") + "\n## Decisions\n\n- **D1.** Keep the gate as it is -> AC1\n"
    seed_spec(lore, "the-spec", body, status="draft")
    read = sp.read_spec(lore, "the-spec")
    change = {"number": 1, "heading": "Decide the retry", "kind": "decides", "does": "d", "why": "w",
              "recommendation": "r", "reason": "x", "options": [], "findings": [],
              "edits": [{"before": "Third thing works.", "after": "Third thing works, and says why it failed."}]}
    view = dict(title="The spec", spec="the-spec", changes=[change],
                settlements={1: {"settlement": "own-words", "decision": "Say why a third attempt failed"}},
                body=read.body, revision=read.revision, recorded=read.revision, notice=())

    outcome, _ = gauntlet_settle.write(tmp_path, view=view, vault=read.vault, shown=gw.build(**view).message,
                                       runner=lore)

    assert outcome == "written"
    rc, out, err = run(lore, capsys, "section", "--spec", "the-spec", "--name", "Decisions")
    assert (rc, out) == (
        0, "## Decisions\n\n- **D1.** Keep the gate as it is -> AC1\n"
           "- **D2.** Say why a third attempt failed \u2192 AC3\n"), err


def test_section_refuses_a_heading_the_spec_does_not_have(lore, capsys):
    seed_spec(lore, "the-spec", spec_body())
    rc, out, err = run(lore, capsys, "section", "--spec", "the-spec", "--name", "Open Questions")
    assert (rc, out, code_of(err)) == (1, "", "section-not-found")


@pytest.mark.parametrize(("done_slice", "covered"), [(True, ["AC1"]), (False, [])], ids=["done-slice", "none-done"])
def test_slice_inputs_counts_a_done_slice_missing_from_the_ledger_as_covered_without_writing(
    done_slice, covered, lore, capsys, tmp_path
):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    ids = [spec]
    if done_slice:
        ids.append(seed_done_slice(lore, "the-spec"))
    before = revisions(lore, ids)
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    tokens = json.loads(out_file.read_text())["tokens"]
    assert tokens["covered"] == covered
    assert tokens["candidates"] == [c for c in CRITERIA if c not in covered]
    assert revisions(lore, ids) == before


def test_slice_inputs_extends_a_ledger_line_that_lacks_its_parents_coverage(lore, capsys, tmp_path):
    parent = seed_done_slice(lore, "the-spec", title="legacy slice")
    legacy = f"- **legacy slice** — you can do the first thing. (`{parent}`, closed {'2026-01-02'})"
    seed_spec(lore, "the-spec", spec_body(ledger=[legacy]))
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    assert json.loads(out_file.read_text())["tokens"]["covered"] == ["AC1"]


def stamp_updated_at(lore, task, stamp):
    """Make lore report `stamp` as the update time of `task`, keeping the rest of its real record."""
    shown = json.loads(lore(["record", "show", "--json", task]).stdout)
    shown["sidecar"]["updated-at"] = stamp
    lore.inject(lambda a, stdin: a[:2] == ["record", "show"] and task in a, returncode=0, stdout=json.dumps(shown))


@pytest.mark.parametrize(
    ("parents", "expected"),
    [
        ([("alpha", "done", "2026-03-01")], "task/alpha"),
        ([("alpha", "dropped", "2026-03-01")], "task/alpha"),
        ([("alpha", "done", "2026-03-01"), ("omega", "done", "2026-02-01")], "task/alpha"),
        ([("alpha", "done", "2026-02-01"), ("omega", "dropped", "2026-03-01")], "task/omega"),
        ([("alpha", "dropped", "2026-03-01"), ("omega", "done", "2026-02-01")], "task/alpha"),
        ([("alpha", "in-progress", "2026-03-01")], None),
        ([], None),
    ],
    ids=[
        "one-done", "one-dropped", "newest-done-of-two", "newer-dropped-beats-older-done",
        "newer-done-beats-older-dropped", "an-open-slice-is-not-a-parent-to-move-under", "none",
    ],
)
def test_each_open_entry_carries_the_most_recently_updated_ended_slice_parent(
    parents, expected, lore, capsys, tmp_path
):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    for name, status, stamp in parents:
        stamp_updated_at(lore, seed_task(lore, name, "**Value claim:** x.\n", status, "the-spec"), f"{stamp}T10:00:00Z")
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    assert [(e["id"], e["parent"]) for e in json.loads(out_file.read_text())["entries"]] == [("F1", expected)]


def security_entry(n, ref, title="Security finding at a.py:3"):
    return (
        f"- **F{n}.** {title} (ref {ref})\n  - status: open\n  - what: a security finding at a.py:3\n"
        "  - where: `a.py`\n  - found: security finding — see location\n"
    )


@pytest.mark.parametrize(
    "detail",
    [
        "the upload handler trusts the file name, so a name can climb out of the folder",
        "the session token is compared with ==, so a timing probe can recover it",
    ],
    ids=["path-climb", "timing-compare"],
)
def test_a_security_entrys_local_detail_reaches_the_slice_proposers_inputs(
    detail, lore, capsys, tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    env = {"XDG_CACHE_HOME": str(tmp_path / "cache")}
    (tmp_path / "cache" / "craft").mkdir(parents=True, mode=0o700)
    found_work.store_detail(env, "abcd1234", detail)
    followups = security_entry(1, "abcd1234") + "\n" + security_entry(2, "feed5678")
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=followups))
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    entries = {e["id"]: e for e in json.loads(out_file.read_text())["entries"]}
    assert entries["F1"]["detail"] == detail
    assert entries["F2"]["detail"] == found_work.NO_LOCAL_DETAIL


def test_a_credential_in_a_stored_detail_never_reaches_the_slice_proposers_inputs(lore, capsys, tmp_path, monkeypatch):
    secret = "AKIAABCDEFGHIJKLMNOP"
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (tmp_path / "cache" / "craft").mkdir(parents=True, mode=0o700)
    env = {"XDG_CACHE_HOME": str(tmp_path / "cache")}
    found_work.store_detail(env, "abcd1234", f"the deploy key {secret} is logged")
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=security_entry(1, "abcd1234")))
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    detail = json.loads(out_file.read_text())["entries"][0]["detail"]
    assert detail.startswith("the deploy key ") and detail.endswith(" is logged") and secret not in out_file.read_text()


def test_an_entry_that_is_not_a_security_finding_has_no_detail_even_when_its_title_ends_in_a_ref(
    lore, capsys, tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (tmp_path / "cache" / "craft").mkdir(parents=True, mode=0o700)
    found_work.store_detail({"XDG_CACHE_HOME": str(tmp_path / "cache")}, "abcd1234", "kept for another entry")
    plain = security_entry(1, "abcd1234", title="A plain cleanup")
    plain = plain.replace("security finding — see location", "while building")
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=plain))
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    entry = json.loads(out_file.read_text())["entries"][0]
    assert (entry["security"], entry["detail"]) == (False, None)


def test_snapshot_names_only_slice_parents_and_the_spec_revision(lore, capsys, tmp_path):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    parent = seed_task(lore, "open slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    seed_task(lore, "a follow-up", "left over\n", "open", "the-spec", labels=())
    seed_task(lore, "a done slice", "**Value claim:** y.\n**Covers:** AC1\n", "done", "the-spec")
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    snapshot = json.loads(out_file.read_text())["snapshot"]
    assert snapshot == {
        "spec": "the-spec",
        "spec_revision": revisions(lore, [spec])[spec][0],
        "open_slice_parents": [parent.removeprefix("task/")],
    }


def test_a_loose_search_hit_for_an_unlabelled_task_is_not_an_open_slice(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    parent = seed_task(lore, "open slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    seed_task(lore, "a follow-up", "left over\n", "open", "the-spec", labels=())
    loose = lore(["search", "kind:task related-spec:the-spec", "--json", "--limit", "100"])
    lore.inject(["search"], returncode=0, stdout=loose.stdout)
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    assert json.loads(out_file.read_text())["snapshot"]["open_slice_parents"] == [parent.removeprefix("task/")]


@pytest.mark.parametrize("spec", ["../escape", "-flag", "has space"], ids=["dotdot", "leading-dash", "space"])
def test_a_spec_name_failing_the_safe_shape_stops_before_any_lore_call(spec, lore, capsys, tmp_path):
    rc, out, err = run(lore, capsys, "slice-inputs", f"--spec={spec}", "--out", str(tmp_path / "x.json"))
    assert (rc, out, code_of(err)) == (2, "", "invalid-name")
    assert lore.calls == []


@pytest.mark.parametrize("vault", ["../escape", "-flag", "has space"], ids=["dotdot", "leading-dash", "space"])
def test_a_vault_name_failing_the_safe_shape_stops_before_any_lore_call(vault, lore, capsys, tmp_path):
    out_file = str(tmp_path / "x.json")
    rc, out, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", f"--vault={vault}", "--out", out_file)
    assert (rc, out, code_of(err)) == (2, "", "invalid-name")
    assert lore.calls == []


def test_a_task_name_from_lore_failing_the_safe_shape_never_reaches_a_command(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    vault_dir = lore(["vault", "ls"]).stdout.split("\t")[2].strip()
    hit = {"id": f"{vault_dir}/task/bad name", "vault": vault_dir, "kind": "task"}
    lore.inject(["search"], returncode=0, stdout=json.dumps({"hits": [hit], "truncated": False}))
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(tmp_path / "x.json"))
    assert (rc, code_of(err)) == (2, "invalid-name")
    assert not any("bad name" in " ".join(argv) for argv, _ in lore.calls)


def test_the_inputs_file_holds_only_the_listed_parts(lore, capsys, tmp_path):
    long_gauntlet = "\n".join(f"GAUNTLET-LINE-{i} a finding" for i in range(40))
    parent = seed_done_slice(lore, "the-spec", claim="LEDGER-CLAIM-TEXT slice")
    ledger = [f"- **first slice** — LEDGER-CLAIM-TEXT slice. (`{parent}`, closed 2026-01-02, covers AC1)"]
    spec_text = spec_body(
        ledger=ledger, gauntlet=long_gauntlet, questions="Should it be fast?", followups=ENTRY
    )
    seed_spec(lore, "the-spec", spec_text)
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    text = out_file.read_text()
    inputs = json.loads(text)
    assert sorted(inputs) == [
        "basis", "close_stuck", "entries", "left", "open_questions", "snapshot", "spec", "tokens",
    ]
    assert "GAUNTLET-LINE" not in text and "LEDGER-CLAIM-TEXT" not in text
    assert inputs["open_questions"] == "Should it be fast?"
    assert [e["id"] for e in inputs["entries"]] == ["F1"]
    assert inputs["left"] == {"AC2": "Second thing works.", "AC3": "Third thing works."}
    assert stat.S_IMODE(out_file.stat().st_mode) == 0o600


def test_the_inputs_file_refuses_a_symlink_as_its_target(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    target = tmp_path / "real.json"
    target.write_text("{}")
    link = tmp_path / "inputs.json"
    link.symlink_to(target)
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(link))
    assert (rc, code_of(err)) == (2, "unsafe-output")
    assert target.read_text() == "{}"


NINE = {f"AC{n}": "A fixture criterion. *Verified by: automated assertion.*" for n in range(1, 10)}


@pytest.mark.parametrize(
    ("covers", "partial", "covered", "partly", "left", "eligible"),
    [
        (None, None, "none", "none", "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9", "no"),
        ("AC2, AC5", None, "AC2, AC5", "none", "AC1, AC3, AC4, AC6, AC7, AC8, AC9", "yes"),
        (None, "AC7", "none", "AC7", "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9", "yes"),
        ("AC5", "AC2", "AC5", "AC2", "AC1, AC2, AC3, AC4, AC6, AC7, AC8, AC9", "yes"),
    ],
    ids=["no-coverage", "covers-only", "partial-only", "covers-and-partial"],
)
def test_a_done_slice_missing_from_the_ledger_gets_a_line_that_carries_exactly_its_coverage(
    covers, partial, covered, partly, left, eligible
):
    from test_candidate_set import _run, _tokens

    parent = sp.Parent(
        "streaming-export", "The streaming export slice", "Exports stream.", covers, partial, "2026-09-03"
    )
    body = sp.reconcile(spec_body(NINE, ledger=[]), [parent])

    result = _run(body)
    assert result.returncode == 0, result.stderr
    tokens = _tokens(result.stdout)
    assert (tokens["covered"], tokens["partial"], tokens["candidates"], tokens["complete-eligible"]) == (
        covered, partly, left, eligible)


# -- a ledger line that lacks its parent's coverage ----------------------------


def _legacy(name, covers=None, partial=None):
    return sp.Parent(name, name, "A claim.", covers, partial, "2026-01-01")


def _entries(body):
    import candidate_set

    return {e.task_id: e for e in candidate_set.parse_ledger_entries(body)}


def test_a_no_token_ledger_line_gains_its_parents_coverage_once_and_a_second_pass_changes_nothing():
    from test_ledger_gate import BACKFILL_MONOTONIC

    parent = _legacy("legacy", covers="AC1, AC2")
    once = sp.reconcile(BACKFILL_MONOTONIC, [parent])

    assert _entries(BACKFILL_MONOTONIC)["legacy"].covers == []
    assert _entries(once)["legacy"].covers == ["AC1", "AC2"]
    assert sp.reconcile(once, [parent]) == once
    assert len(_entries(once)) == 1


def test_a_ledger_line_that_already_carries_a_token_is_never_rewritten_when_its_parent_disagrees(tmp_path):
    from test_ledger_gate import WIDENED_CONTRADICTS_PARENT, _run, _write_parent_coverage

    result = sp.reconcile(WIDENED_CONTRADICTS_PARENT, [_legacy("alpha", covers="AC9")])

    assert result == WIDENED_CONTRADICTS_PARENT
    gate = _run(result, ["--parent-coverage", _write_parent_coverage(tmp_path, {"alpha": {"covers": "AC9"}})])
    assert gate.returncode == 1 and "coverage-contradicts-parent" in gate.stderr


def test_a_no_token_ledger_line_stays_as_it_is_when_its_parent_carries_no_coverage_either():
    from test_ledger_gate import BACKFILL_MONOTONIC, _run

    assert sp.reconcile(BACKFILL_MONOTONIC, [_legacy("legacy")]) == BACKFILL_MONOTONIC
    assert _run(BACKFILL_MONOTONIC).returncode == 0


def test_a_lenient_ledger_line_that_already_names_coverage_is_not_extended_on_any_pass():
    lenient = (
        "## Acceptance Criteria\n\n- **AC1.** A fixture criterion.\n- **AC2.** A fixture criterion.\n\n"
        "## Slices\n\n- **First slice** — a fixture value claim with a malformed parenthetical. "
        "(`task/lenient`, covers AC1)\n"
    )
    parent = _legacy("lenient", covers="AC2")
    once = sp.reconcile(lenient, [parent])
    assert once == lenient
    assert sp.reconcile(sp.reconcile(once, [parent]), [parent]) == lenient


def test_the_ledger_gate_and_the_candidate_set_accept_a_ledger_after_its_lines_gain_their_coverage(tmp_path):
    from test_candidate_set import _run as run_candidates
    from test_ledger_gate import _run as run_ledger, _write_parent_coverage

    fixture = (Path(__file__).parent / "fixtures" / "ledger_backfill_end_to_end.md").read_text(encoding="utf-8")
    before = run_candidates(fixture)
    assert "complete-eligible: no" in before.stdout and "candidates: AC1, AC2" in before.stdout

    parents = [_legacy("legacy-one", covers="AC1"), _legacy("legacy-two", covers="AC2")]
    body = sp.reconcile(fixture, parents)
    coverage = _write_parent_coverage(tmp_path, {"legacy-one": {"covers": "AC1"}, "legacy-two": {"covers": "AC2"}})

    assert run_ledger(body, ["--parent-coverage", coverage]).returncode == 0
    after = run_candidates(body)
    assert "complete-eligible: yes" in after.stdout and "candidates: none" in after.stdout
