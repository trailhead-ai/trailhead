"""slice_prepare.py: the slice step file's `prepare` step. One row per outcome, each over a seeded vault read
through a real in-process lore, and every row proves no record's revision changed.

The outcome is the `outcome:` line on stdout (exit 0); only a script that could not run exits 2.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner, seam_env
from _waiting_entry import check_entry_with_history
from test_found_work import restored_followups
from test_spec_parts import ENTRY, revisions, seed_done_slice, seed_spec, seed_task, spec_body

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import candidate_set  # noqa: E402
import covers_gate  # noqa: E402
import slice_prepare as prep  # noqa: E402
import slice_render as sr  # noqa: E402

RUN = "20261205T101500Z-a1b2c3"
OTHER_RUN = "20261205T101500Z-ffffff"
ONE = {"AC1": "The only thing works. *Verified by: automated assertion.*"}
MANUAL = {
    "AC1": "First works. *Verified by: automated assertion.*",
    "AC2": "The banner shows. *Verified by: manual check.*",
}
SET_ASIDE = "- **AC1.** set aside\n  - waits on: legal sign-off\n  - 2026-11-03 waiting: parked\n"
FOLDED = ENTRY.replace("status: open", "status: folded into task/other-slice")
SECURITY_ENTRY = ENTRY.replace("A deferred cleanup", "Security finding at a.py:3")
STUCK_PARENT = (
    "**Value claim:** you can close with a check waiting.\n\n**Covers:** AC2\n\n"
    "## Criterion observations\n\n- **AC2** — manual-check — looked at the banner\n\n"
    "## End Phases\n\n" + "".join(f"- [x] Phase {n} — step\n" for n in range(1, 6)) + "- [ ] Phase 6 — close\n"
)


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def run(lore, capsys, tmp_path, *argv, spec="--spec=the-spec"):
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    rc = prep.main([spec, "--dir", str(out_dir), *argv], runner=lore)
    captured = capsys.readouterr()
    fields: dict[str, list[str]] = {}
    for line in captured.out.splitlines():
        key, _, value = line.partition(": ")
        fields.setdefault(key, []).append(value)
    return rc, fields, captured.err, out_dir


def slice_parent(lore, status="in-progress", labels=("craft/slice-parent=",), body="**Value claim:** x.\n"):
    return seed_task(lore, "open slice", body, status, "the-spec", labels=labels)


# Each row seeds a vault and returns (the records it holds, the extra argv, the expected fields). A field's
# expected list is compared whole; the ids of the records are compared before and after for revisions.
def case_candidates(lore):
    return [seed_spec(lore, "the-spec", spec_body(ledger=[]))], [], {
        "outcome": ["candidates"], "candidates": ["AC1, AC2, AC3"], "basis": ["gate-certified"]}


def case_draft(lore):
    return [seed_spec(lore, "the-spec", spec_body(), status="draft")], [], {
        "outcome": ["refused"], "reason-code": ["status-draft"]}


def case_planned(lore):
    return [seed_spec(lore, "the-spec", spec_body(), status="planned")], [], {
        "outcome": ["refused"], "reason-code": ["status-planned"]}


def case_complete_status(lore):
    return [seed_spec(lore, "the-spec", spec_body(), status="complete")], [], {
        "outcome": ["complete"], "ended": ["already-complete"]}


def case_every_criterion_covered_by_a_done_slice(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ONE, ledger=[]))
    return [spec, seed_done_slice(lore, "the-spec")], [], {"outcome": ["complete"], "ended": ["criteria-met"]}


def case_everything_left_waits_on_a_check(lore):
    return [seed_spec(lore, "the-spec", spec_body(ONE, ledger=[], waiting=SET_ASIDE))], [], {
        "outcome": ["waiting"], "waiting": ["AC1"]}


ENDED = ("passed", "closed", "released")
TWO = {
    "AC1": "First works. *Verified by: automated assertion.*",
    "AC2": "Second works. *Verified by: automated assertion.*",
}


def _ended_entry_beside_a_covering_slice(status):
    def case(lore):
        waiting = check_entry_with_history("AC1", status)
        spec = seed_spec(lore, "the-spec", spec_body(ONE, ledger=[], waiting=waiting))
        return [spec, seed_done_slice(lore, "the-spec")], [], {"outcome": ["complete"], "ended": ["criteria-met"]}

    case.__name__ = f"case_a_{status}_entry_ends_the_spec_once_a_done_slice_covers_it"
    return case


def _ended_entry_without_a_covering_slice(status):
    def case(lore):
        waiting = check_entry_with_history("AC1", status)
        return [seed_spec(lore, "the-spec", spec_body(ONE, ledger=[], waiting=waiting))], [], {
            "outcome": ["candidates"], "candidates": ["AC1"]}

    case.__name__ = f"case_a_{status}_entry_leaves_an_uncovered_criterion_a_candidate"
    return case


def case_an_entry_still_waiting_holds_the_spec_waiting_despite_a_covering_slice(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ONE, ledger=[], waiting=check_entry_with_history("AC1")))
    return [spec, seed_done_slice(lore, "the-spec")], [], {"outcome": ["waiting"], "waiting": ["AC1"]}


def case_closed_on_one_criterion_with_the_other_still_waiting_is_waiting_on_the_other(lore):
    waiting = check_entry_with_history("AC1", "closed") + check_entry_with_history("AC2")
    spec = seed_spec(lore, "the-spec", spec_body(TWO, ledger=[], waiting=waiting))
    return [spec, seed_done_slice(lore, "the-spec", covers="AC1, AC2")], [], {
        "outcome": ["waiting"], "waiting": ["AC2"]}


def case_closed_on_one_criterion_with_passed_on_the_other_is_complete(lore):
    waiting = check_entry_with_history("AC1", "closed") + check_entry_with_history("AC2", "passed")
    spec = seed_spec(lore, "the-spec", spec_body(TWO, ledger=[], waiting=waiting))
    return [spec, seed_done_slice(lore, "the-spec", covers="AC1, AC2")], [], {
        "outcome": ["complete"], "ended": ["criteria-met"]}


def case_a_failed_check_returns_its_criterion_to_the_candidates(lore):
    failed = SET_ASIDE + "  - 2026-11-04 failed: the check did not hold\n"
    return [seed_spec(lore, "the-spec", spec_body(ONE, ledger=[], waiting=failed))], [], {
        "outcome": ["candidates"], "candidates": ["AC1"]}


def case_entries_folded_into_a_slice_that_ended(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ONE, ledger=[], followups=FOLDED))
    return [spec, seed_done_slice(lore, "the-spec")], [], {
        "outcome": ["stopped"], "reason-code": ["entries-folded"], "entries-folded": ["F1"]}


def case_a_done_slice_without_coverage_leaves_completion_uncertified(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ONE, ledger=[]))
    first = seed_done_slice(lore, "the-spec")
    second = seed_task(lore, "second slice", "**Value claim:** another.\n", "done", "the-spec")
    return [spec, first, second], [], {
        "outcome": ["stopped"], "reason-code": ["completion-not-certified"]}


def case_open_slice_parent(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    return [spec, slice_parent(lore)], [], {
        "outcome": ["open-slice"], "open-slice": ["task/open-slice | open slice | build-unfinished"]}


def case_an_open_slice_parent_that_is_blocked_is_refused_with_its_reason(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    return [spec, slice_parent(lore, status="blocked")], [], {
        "outcome": ["open-slice"], "open-slice": ["task/open-slice | open slice | parent-blocked"]}


def case_spec_linked_follow_up_is_not_an_open_slice(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    follow_up = seed_task(lore, "a follow-up", "left over\n", "open", "the-spec", labels=())
    return [spec, follow_up], [], {"outcome": ["candidates"]}


def case_parent_carrying_this_runs_id(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    parent = slice_parent(lore, labels=("craft/slice-parent=", f"craft/slice-run={RUN}"))
    return [spec, parent], ["--run", RUN], {"outcome": ["adopt"], "adopt": ["task/open-slice"]}


def case_parent_carrying_another_runs_id(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    parent = slice_parent(lore, labels=("craft/slice-parent=", f"craft/slice-run={OTHER_RUN}"))
    return [spec, parent], ["--run", RUN], {"outcome": ["open-slice"]}


def case_parent_stuck_only_on_its_manual_check(lore):
    spec = seed_spec(lore, "the-spec", spec_body(MANUAL, ledger=[]))
    parent = slice_parent(lore, body=STUCK_PARENT)
    return [spec, parent], [], {
        "outcome": ["candidates"], "close-stuck": ["task/open-slice | AC2"]}


def case_entries_without_a_verdict_after_a_build(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    return [spec, seed_done_slice(lore, "the-spec")], [], {
        "outcome": ["needs-check"], "items": ["1"], "check-parent": ["task/first-slice"]}


def case_entries_without_a_verdict_once_checked(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    return [spec, seed_done_slice(lore, "the-spec")], ["--after-check"], {"outcome": ["candidates"]}


def case_entries_without_a_verdict_before_any_build(lore):
    return [seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))], [], {
        "outcome": ["candidates"]}


def case_ledger_line_whose_parent_does_not_exist(lore):
    ghost = "- **ghost** — never built. (`task/ghost`, closed 2026-01-02, covers AC1)"
    return [seed_spec(lore, "the-spec", spec_body(ledger=[ghost]))], [], {
        "outcome": ["refused"], "reason-code": ["orphaned-ledger-entry"]}


CASES = [
    case_candidates, case_draft, case_planned, case_complete_status,
    case_every_criterion_covered_by_a_done_slice, case_everything_left_waits_on_a_check,
    case_an_entry_still_waiting_holds_the_spec_waiting_despite_a_covering_slice,
    *[_ended_entry_beside_a_covering_slice(status) for status in ENDED],
    *[_ended_entry_without_a_covering_slice(status) for status in ENDED],
    case_closed_on_one_criterion_with_the_other_still_waiting_is_waiting_on_the_other,
    case_closed_on_one_criterion_with_passed_on_the_other_is_complete,
    case_a_failed_check_returns_its_criterion_to_the_candidates,
    case_entries_folded_into_a_slice_that_ended, case_a_done_slice_without_coverage_leaves_completion_uncertified,
    case_open_slice_parent, case_an_open_slice_parent_that_is_blocked_is_refused_with_its_reason,
    case_spec_linked_follow_up_is_not_an_open_slice, case_parent_carrying_this_runs_id,
    case_parent_carrying_another_runs_id, case_parent_stuck_only_on_its_manual_check,
    case_entries_without_a_verdict_after_a_build, case_entries_without_a_verdict_once_checked,
    case_entries_without_a_verdict_before_any_build, case_ledger_line_whose_parent_does_not_exist,
]


@pytest.mark.parametrize("case", CASES, ids=[c.__name__.removeprefix("case_") for c in CASES])
def test_each_outcome_is_reported_and_no_record_changes(case, lore, capsys, tmp_path):
    ids, argv, expected = case(lore)
    before = revisions(lore, ids)
    rc, fields, err, out_dir = run(lore, capsys, tmp_path, *argv)
    assert rc == 0, err
    for key, values in expected.items():
        assert fields.get(key) == values, (key, fields)
    assert revisions(lore, ids) == before


def test_the_candidates_outcome_writes_the_inputs_file_holding_the_candidate_set(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, _, out_dir = run(lore, capsys, tmp_path)
    inputs = json.loads((out_dir / "slice-inputs.json").read_text())
    assert (rc, fields["inputs"], inputs["tokens"]["candidates"]) == (
        0, [str(out_dir / "slice-inputs.json")], ["AC1", "AC2", "AC3"])


def test_a_refusal_writes_no_inputs_file(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(), status="draft")
    _, _, _, out_dir = run(lore, capsys, tmp_path)
    assert list(out_dir.iterdir()) == []


def test_needs_check_writes_the_items_of_entries_lacking_a_verdict(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    seed_done_slice(lore, "the-spec")
    _, fields, _, out_dir = run(lore, capsys, tmp_path)
    items = json.loads((out_dir / "items.json").read_text())
    assert [i["id"] for i in items] == ["F1"]
    assert fields["items-file"] == [str(out_dir / "items.json")]


@pytest.mark.parametrize("row_name", ["checker drop", "checker merge"])
def test_a_restored_entry_is_not_an_item_so_no_check_is_needed(lore, capsys, tmp_path, row_name):
    followups = restored_followups(tmp_path / "restore", capsys, row_name)
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=followups))
    seed_done_slice(lore, "the-spec")
    _, fields, _, out_dir = run(lore, capsys, tmp_path)
    assert "items-file" not in fields
    assert not (out_dir / "items.json").exists()


def test_a_spec_name_failing_the_safe_shape_is_refused_before_any_lore_call(lore, capsys, tmp_path):
    rc, fields, _, _ = run(lore, capsys, tmp_path, spec="--spec=-flag")
    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["invalid-name"])
    assert lore.calls == []


def test_a_spec_that_does_not_exist_is_refused(lore, capsys, tmp_path):
    rc, fields, _, _ = run(lore, capsys, tmp_path, spec="--spec=no-such-spec")
    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["spec-not-found"])


def test_a_failed_search_is_a_refusal_not_an_absence_of_open_slices(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    lore.inject(["search"], returncode=1, stderr="boom")
    rc, fields, _, _ = run(lore, capsys, tmp_path)
    assert (rc, fields["outcome"]) == (0, ["refused"])


def test_an_entry_folded_into_a_dropped_slice_is_open_in_the_slice_inputs(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=FOLDED))
    seed_task(lore, "other slice", "**Value claim:** x.\n", "dropped", "the-spec")
    rc, fields, err, out_dir = run(lore, capsys, tmp_path, "--after-check")
    inputs = json.loads((out_dir / "slice-inputs.json").read_text())
    assert (rc, fields["outcome"]) == (0, ["candidates"]), err
    assert [(e["id"]) for e in inputs["entries"]] == ["F1"]


def test_a_failed_reopen_keeps_the_outcome_and_notes_its_reason_code(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=FOLDED))
    seed_task(lore, "other slice", "**Value claim:** x.\n", "dropped", "the-spec")
    lore.inject(["record", "update"], stderr="boom")
    rc, fields, err, _ = run(lore, capsys, tmp_path, "--after-check")
    assert (rc, fields["outcome"], fields["note"]) == (0, ["candidates"], ["reopen-abandoned: write-failed"]), err


def test_a_reopen_that_succeeds_adds_no_note(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=FOLDED))
    seed_task(lore, "other slice", "**Value claim:** x.\n", "dropped", "the-spec")
    _, fields, _, _ = run(lore, capsys, tmp_path, "--after-check")
    assert "note" not in fields


def test_abandoned_entries_are_reopened_only_once_the_ledger_is_certified(lore, capsys, tmp_path):
    ghost = "- **ghost** — never built. (`task/ghost`, closed 2026-01-02, covers AC1)"
    seed_spec(lore, "the-spec", spec_body(ledger=[ghost], followups=FOLDED))
    seed_task(lore, "other slice", "**Value claim:** x.\n", "dropped", "the-spec")
    _, fields, _, _ = run(lore, capsys, tmp_path, "--after-check")
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["orphaned-ledger-entry"])
    assert [argv for argv, _ in lore.calls if argv[:2] == ["record", "update"]] == []


def test_an_entry_folded_into_a_done_slice_that_built_it_stays_closed_while_one_folded_into_a_dropped_slice_reopens(
    lore, capsys, tmp_path
):
    built = ENTRY.replace("status: open", "status: folded into task/other-slice")
    abandoned = ENTRY.replace("**F1.**", "**F2.**").replace("status: open", "status: folded into task/dropped-slice")
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=built + abandoned))
    seed_done_slice(lore, "the-spec", title="other slice")
    seed_task(lore, "dropped slice", "**Value claim:** x.\n", "dropped", "the-spec")
    child = lore(["record", "create", "--kind", "task", "--title", "Build the helper", "--status", "done",
                  "--parent", "other-slice"], "**Delivers:** Resolves spec/the-spec#F1: A deferred cleanup\n")
    assert child.returncode == 0, child.stderr
    rc, fields, err, out_dir = run(lore, capsys, tmp_path, "--after-check")
    inputs = json.loads((out_dir / "slice-inputs.json").read_text())
    assert (rc, fields["outcome"], "note" in fields) == (0, ["candidates"], False), (fields, err)
    assert [e["id"] for e in inputs["entries"]] == ["F2"]


def _unreadable_reading(entry):
    return None


def _failing_reading(entry):
    raise ValueError("no reading")


@pytest.mark.parametrize("reading", [_unreadable_reading, _failing_reading], ids=["missing", "raises"])
def test_an_entry_whose_security_reading_cannot_be_read_refuses_the_prepare(
    reading, lore, capsys, tmp_path, monkeypatch
):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    monkeypatch.setattr(prep.found_work, "_is_security_urgent", reading)
    rc, fields, err, out_dir = run(lore, capsys, tmp_path, "--after-check")
    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["security-reading-unreadable"]), err
    assert not (out_dir / "slice-inputs.json").exists()


def test_a_security_entry_is_urgent_in_the_slice_inputs(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=SECURITY_ENTRY))
    _, _, _, out_dir = run(lore, capsys, tmp_path, "--after-check")
    entry = json.loads((out_dir / "slice-inputs.json").read_text())["entries"][0]
    assert (entry["security"], entry["security_urgent"]) == (True, True)


def test_the_inputs_file_names_the_done_slice_parent_each_open_entry_moves_under(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    seed_done_slice(lore, "the-spec")
    _, _, _, out_dir = run(lore, capsys, tmp_path, "--after-check")
    entries = json.loads((out_dir / "slice-inputs.json").read_text())["entries"]
    assert [(e["id"], e["parent"]) for e in entries] == [("F1", "task/first-slice")]


def test_a_run_id_of_the_wrong_shape_is_a_usage_error(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, err, _ = run(lore, capsys, tmp_path, "--run", "../x")
    assert (rc, fields, "invalid-arguments" in err) == (2, {}, True)


@pytest.mark.seam_real
def test_the_script_runs_as_a_process_against_the_real_lore_cli(lore, tmp_path):  # inert-gate: allow seam smoke
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    done = subprocess.run(
        [sys.executable, str(_SCRIPTS / "slice_prepare.py"), "--spec=the-spec", "--dir", str(out_dir)],
        env=seam_env(lore, tmp_path), capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == "outcome: candidates"


LEDGER_LINE = "- **First slice** — a fixture value claim. (`task/first-slice`, closed 2026-01-01, covers AC1, AC99)"
NINE = {f"AC{n}": "A fixture criterion. *Verified by: automated assertion.*" for n in range(1, 10)}


GATE_REFUSALS = [
    (
        "malformed-coverage-token",
        spec_body(NINE, ledger=[LEDGER_LINE.replace("AC1, AC99", "the approval flow")]),
        "AC1",
    ),
    ("undeclared-covered-identifier", spec_body(NINE, ledger=[LEDGER_LINE]), "AC1, AC99"),
    ("coverage-contradicts-parent", spec_body(NINE, ledger=[LEDGER_LINE]), "AC1"),
    ("duplicate-slices-heading", spec_body(NINE, ledger=[]) + "\n## Slices\n\nmore\n", "AC1"),
    (
        "duplicate-acceptance-criteria-heading",
        spec_body(NINE, ledger=[])
        + "\n## Acceptance Criteria\n\n- **AC10.** Another. *Verified by: automated assertion.*\n",
        "AC1",
    ),
    ("malformed-followups-section", spec_body(NINE, ledger=[], followups="- **F1.** x\n  - status: nonsense\n"), "AC1"),
    ("malformed-waiting-section", spec_body(NINE, ledger=[], waiting="garbage line\n- **AC1.** no\n"), "AC1"),
]


@pytest.mark.parametrize(("code", "body", "parent_covers"), GATE_REFUSALS, ids=[g[0] for g in GATE_REFUSALS])
def test_the_code_a_gate_refuses_with_reaches_the_prepare_result_and_the_stop_the_operator_reads(
    code, body, parent_covers, lore, capsys, tmp_path
):
    seed_spec(lore, "the-spec", body)
    seed_done_slice(lore, "the-spec", title="first slice", covers=parent_covers)
    rc, fields, err, out_dir = run(lore, capsys, tmp_path)

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], [code]), err
    assert fields["remedy"]
    assert code in "\n".join(sr._refused_lines(fields))
    assert list(out_dir.iterdir()) == []


# inert-gate: allow code-vs-document consistency check
def test_every_candidate_set_code_the_refusals_table_claims_is_one_the_gate_emits():
    claimed = {code for code, _, _ in GATE_REFUSALS} - {"coverage-contradicts-parent"}
    emitted = {getattr(mod, n) for mod in (candidate_set, covers_gate) for n in dir(mod) if n.endswith("_REASON_CODE")}
    assert claimed <= emitted
