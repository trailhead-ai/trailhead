"""slice_prepare.py: the slice step file's `prepare` step. One row per outcome, each over a seeded vault read
through a real in-process lore, and every row proves no record's revision changed.

The outcome is the `outcome:` line on stdout (exit 0); only a script that could not run exits 2.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, datetime, timezone
from types import SimpleNamespace
from pathlib import Path

import pytest

from _lore_runner import LoreRunner, seam_env
from _waiting_entry import check_entry_with_history
from test_found_work import restored_followups
from test_ship_state import BRANCH, HOSTILE_BRANCH, HOSTILE_FILE, Clock, Gh, Ws, cap, dirty, git
from test_spec_parts import ENTRY, revisions, seed_done_slice, seed_spec, seed_task, spec_body

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import candidate_set  # noqa: E402
import covers_gate  # noqa: E402
import slice_prepare as prep  # noqa: E402
import slice_render as sr  # noqa: E402
import slice_steps  # noqa: E402

RUN = "20261205T101500Z-a1b2c3"
OTHER_RUN = "20261205T101500Z-ffffff"
ONE = {"AC1": "The only thing works. *Verified by: automated assertion.*"}
MANUAL = {
    "AC1": "First works. *Verified by: automated assertion.*",
    "AC2": "The banner shows. *Verified by: manual check.*",
}
SET_ASIDE = "- **AC1.** set aside\n  - waits on: legal sign-off\n  - 2026-11-03 waiting: parked\n"
FOLDED = ENTRY.replace("status: open", "status: folded into task/other-slice")
STALE_NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
STAMPED = ENTRY.replace("  - status: open\n", "  - status: open\n  - since: 2026-12-05\n")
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
    rc = prep.main([spec, "--dir", str(out_dir), *argv], runner=lore, now=STALE_NOW)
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
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[], followups=STAMPED))
    return [spec, seed_done_slice(lore, "the-spec")], [], {
        "outcome": ["needs-check"], "items": ["1"], "check-parent": ["task/first-slice"]}


def case_entries_without_a_verdict_once_checked(lore):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[], followups=STAMPED))
    return [spec, seed_done_slice(lore, "the-spec")], ["--after-check"], {"outcome": ["candidates"]}


def case_entries_without_a_verdict_before_any_build(lore):
    return [seed_spec(lore, "the-spec", spec_body(ledger=[], followups=STAMPED))], [], {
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
    reopen_notes = [n for n in fields.get("note", []) if n.startswith("reopen-abandoned")]
    assert (rc, fields["outcome"], reopen_notes) == (0, ["candidates"], []), (fields, err)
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


# --- the pull request state of the built slices ------------------------------------------------------------------
#
# A separate table and harness from CASES (its rows need a workspace of real git worktrees, an injected forge and
# clock, and tmp_path), run the same way: seed, run prepare, compare the printed fields, prove no record changed.

BRANCH2 = "slice/second"
SECRET = "ghp_SECRETtoken0123456789"


@pytest.fixture(autouse=True)
def hermetic_git(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")


class ByBranch(Gh):
    """A forge answering per pull-request head branch (and per repo when the key is (repo, branch))."""

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        if self.clock is not None:
            self.clock.t += self.cost
        branch = next(a for a in argv if a.startswith("head=")).split(":", 1)[1]
        answer = self.answers.get((self.repos[-1], branch), self.answers.get(branch, []))
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, subprocess.CompletedProcess):
            return answer
        return subprocess.CompletedProcess(argv, 0, answer if isinstance(answer, str) else json.dumps(answer), "")


class Fx:
    def __init__(self, lore, tmp_path, followups=""):
        self.lore = lore
        self.tmp = tmp_path / "fx"
        self.tmp.mkdir()
        self.ws = Ws(self.tmp)
        self.clock = Clock()
        self.gh = ByBranch()
        self.ids = [seed_spec(lore, "the-spec", spec_body(ledger=[], followups=followups))]

    def done(self, title, branch, covers="AC1"):
        labels = ("craft/slice-parent=",) + ((f"craft/branch={branch}",) if branch else ())
        self.ids.append(seed_task(self.lore, title, f"**Value claim:** x.\n\n**Covers:** {covers}\n", "done",
                                  "the-spec", labels=labels))

    def forge(self, answers, cost=0):
        self.gh = ByBranch(answers, self.clock, cost)

    def write_manifest(self):
        listed = [{"name": n, "worktree_path": str(p)} for n, p in self.ws.members]
        (self.ws.root / "manifest.json").write_text(json.dumps({"members": listed}))


def ship_run(fx, capsys, tmp_path, *argv):
    fx.write_manifest()
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    rc = prep.main(["--spec=the-spec", "--dir", str(out_dir), "--repo", str(fx.ws.root), *argv], runner=fx.lore,
                   forge=fx.gh, clock=fx.clock)
    captured = capsys.readouterr()
    fields: dict[str, list[str]] = {}
    for line in captured.out.splitlines():
        key, _, value = line.partition(": ")
        fields.setdefault(key, []).append(value)
    return rc, fields, captured, out_dir


def one_member(fx, branch=BRANCH, **kw):
    fx.ws.add("a", holds=True, **kw)


def row_merged(fx):
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    fx.forge({BRANCH: [cap("merged")]})
    return {"outcome": ["candidates"], "candidates": ["AC2, AC3"]}, True


def row_open(fx):
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    fx.forge({BRANCH: [cap("open")]})
    return {"outcome": ["pr-open"], "parent": ["task/alpha-slice"], "branch": [BRANCH], "repo": ["o/a"],
            "number": ["15306"], "others": ["0"], "candidates": None, "inputs": None}, False


def row_closed(fx):
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    fx.forge({BRANCH: [cap("closed")]})
    return {"outcome": ["pr-closed"], "parent": ["task/alpha-slice"], "branch": [BRANCH], "repo": ["o/a"],
            "number": ["15303"], "others": ["0"], "candidates": None}, False


def row_unshipped(fx):
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    return {"outcome": ["unshipped"], "parent": ["task/alpha-slice"], "branch": [BRANCH], "repo": None,
            "number": None, "others": None, "candidates": None}, False


def row_unshipped_untracked_file_only(fx):
    path = fx.ws.add("a", holds=True)
    (path / "scratch.txt").write_text("untracked\n")
    fx.done("alpha slice", BRANCH)
    return {"outcome": ["unshipped"]}, False


def row_unshipped_without_upstream_while_another_member_is_dirty_and_ahead(fx):
    fx.ws.add("a", holds=True)
    b = fx.ws.add("b")
    dirty(b)
    (b / "g.txt").write_text("g\n")
    git(b, "add", "g.txt")
    git(b, "commit", "-qm", "ahead")
    fx.done("alpha slice", BRANCH)
    return {"outcome": ["unshipped"]}, False


def row_unshipped_with_a_gone_upstream(fx):
    a = fx.ws.add("a", holds=True)
    git(a, "config", f"branch.{BRANCH}.remote", "origin")
    git(a, "config", f"branch.{BRANCH}.merge", f"refs/heads/{BRANCH}")
    fx.done("alpha slice", BRANCH)
    return {"outcome": ["unshipped"]}, False


def unreadable(detail, answer):
    def row(fx):
        one_member(fx)
        fx.done("alpha slice", BRANCH)
        fx.forge({BRANCH: answer})
        return {"outcome": ["refused"], "reason-code": ["pr-unreadable"], "detail-code": [detail], "member": ["a"],
                "branch": [BRANCH], "repo": ["o/a"], "candidates": None}, False

    return row


def row_credential_stderr_never_reaches_the_refusal(fx):
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    fx.forge({BRANCH: subprocess.CompletedProcess([], 1, "", f"error: token {SECRET} rejected for /home/u/.config")})
    return {"outcome": ["refused"], "reason-code": ["pr-unreadable"], "detail-code": ["gh-failed"]}, False


def row_open_and_merged_parents_report_open_for_the_open_one(fx):
    one_member(fx)
    fx.done("alpha slice", BRANCH, "AC1")
    fx.done("beta slice", BRANCH2, "AC2")
    fx.forge({BRANCH: [cap("merged")], BRANCH2: [cap("open")]})
    return {"outcome": ["pr-open"], "parent": ["task/beta-slice"], "branch": [BRANCH2], "number": ["15306"],
            "others": ["0"]}, False


def two_parents_in_one_state(state):
    def row(fx):
        one_member(fx)
        fx.done("alpha slice", BRANCH, "AC1")
        fx.done("beta slice", BRANCH2, "AC2")
        fx.forge({BRANCH: [cap(state, 0)], BRANCH2: [cap(state, 1)]})
        return {"outcome": [f"pr-{state}"], "parent": ["task/alpha-slice"], "branch": [BRANCH], "repo": ["o/a"],
                "number": [str(cap(state, 0)["number"])], "others": ["1"]}, False

    return row


def row_a_done_parent_of_another_spec_is_not_read(fx):
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    other = seed_task(fx.lore, "foreign slice", "**Value claim:** x.\n", "done", "other-spec",
                      labels=("craft/slice-parent=", f"craft/branch={BRANCH2}"))
    fx.ids.append(other)
    fx.forge({BRANCH: [cap("merged")], BRANCH2: [cap("open")]})
    return {"outcome": ["candidates"]}, True


def fresh(kind):
    def row(fx):
        fx.ws.add("a")
        fx.done("alpha slice", BRANCH)
        fx.forge({BRANCH: [cap(kind)]})
        return {"merged": {"outcome": ["candidates"]}, "open": {"outcome": ["pr-open"]},
                "closed": {"outcome": ["pr-closed"]}}[kind], kind == "merged"

    return row


def row_fresh_workspace_with_no_pull_request_and_no_branch_is_refused(fx):
    fx.ws.add("a")
    fx.done("alpha slice", BRANCH)
    return {"outcome": ["refused"], "reason-code": ["branch-not-found"], "branch": [BRANCH], "candidates": None}, False


def row_no_member_has_a_github_origin(fx):
    fx.ws.add("a", holds=True, origin=None)
    fx.done("alpha slice", BRANCH)
    return {"outcome": ["refused"], "reason-code": ["no-forge-member"], "candidates": None}, False


def row_dirty_holder_before_a_member_with_an_open_pull_request_reports_open(fx):
    a = fx.ws.add("a", holds=True)
    fx.ws.add("b")
    dirty(a)
    fx.done("alpha slice", BRANCH)
    fx.forge({(("o/b"), BRANCH): [cap("open")]})
    return {"outcome": ["pr-open"]}, False


def branch_state(code, build, **expected):
    def row(fx):
        build(fx)
        fx.done("alpha slice", BRANCH)
        return {"outcome": ["refused"], "reason-code": [code], "candidates": None, "inputs": None, **expected}, False

    return row


def _detached(fx):
    fx.ws.add("a", detach=True)
    fx.ws.ensure_branch()


def _other_branch(fx):
    fx.ws.add("a", branch=HOSTILE_BRANCH)
    fx.ws.ensure_branch()


def _ref_only(fx):
    fx.ws.add("a")
    fx.ws.ensure_branch()


def _sibling(fx):
    fx.ws.add("a")
    fx.sibling = fx.ws.sibling("outside")


def _stale(fx):
    fx.ws.add("a")
    path = fx.ws.sibling("gone")
    subprocess.run(["rm", "-rf", str(path)], check=True)


def _dirty_holder(fx):
    path = fx.ws.add("a", holds=True)
    (path / HOSTILE_FILE).write_text("changed\n")


PAIRS = [
    ("open", "closed", "pr-open"), ("open", "unshipped", "pr-open"), ("open", "merged", "pr-open"),
    ("closed", "unshipped", "pr-closed"), ("closed", "merged", "pr-closed"), ("unshipped", "merged", "unshipped"),
]


def pair_row(first, second, outcome, swap):
    def row(fx):
        a = fx.ws.add("a")
        b = fx.ws.add("b")
        git(a, "checkout", "-q", "-b", BRANCH)
        git(b, "checkout", "-q", "-b", BRANCH2)
        states = (first, second) if not swap else (second, first)
        answers = {}
        for branch, state in zip((BRANCH, BRANCH2), states):
            answers[branch] = [] if state == "unshipped" else [cap(state)]
        fx.done("alpha slice", BRANCH, "AC1")
        fx.done("beta slice", BRANCH2, "AC2")
        fx.forge(answers)
        return {"outcome": [outcome]}, False

    return row


SHIP_CASES = {
    "merged-offers-the-candidates": row_merged,
    "open": row_open,
    "closed-without-merge": row_closed,
    "no-pull-request-held-clean": row_unshipped,
    "unshipped-with-only-an-untracked-file": row_unshipped_untracked_file_only,
    "unshipped-with-another-member-dirty-and-ahead": (
        row_unshipped_without_upstream_while_another_member_is_dirty_and_ahead
    ),
    "unshipped-with-a-gone-upstream": row_unshipped_with_a_gone_upstream,
    "forge-error": unreadable("gh-failed", subprocess.CompletedProcess([], 1, "", "boom")),
    "forge-timeout": unreadable("gh-timeout", subprocess.TimeoutExpired(["gh"], 30)),
    "forge-not-json": unreadable("not-json", "not json at all"),
    "forge-malformed-pull": unreadable("bad-pull-element", [{"state": "open"}]),
    "credential-stderr": row_credential_stderr_never_reaches_the_refusal,
    "two-open-parents": two_parents_in_one_state("open"),
    "two-closed-parents": two_parents_in_one_state("closed"),
    "open-beats-merged-across-parents": row_open_and_merged_parents_report_open_for_the_open_one,
    "a-done-parent-of-another-spec": row_a_done_parent_of_another_spec_is_not_read,
    "fresh-workspace-open": fresh("open"),
    "fresh-workspace-merged": fresh("merged"),
    "fresh-workspace-closed": fresh("closed"),
    "fresh-workspace-nothing": row_fresh_workspace_with_no_pull_request_and_no_branch_is_refused,
    "no-forge-member": row_no_member_has_a_github_origin,
    "dirty-holder-before-an-open-member": row_dirty_holder_before_a_member_with_an_open_pull_request_reports_open,
    "detached-head": branch_state("detached-head", _detached, member=["a"], branch=[BRANCH]),
    "another-branch-checked-out": branch_state("branch-not-checked-out", _other_branch, member=["a"]),
    "branch-only-a-ref": branch_state("branch-not-checked-out", _ref_only, member=["a"]),
    "sibling-worktree": branch_state("branch-in-sibling-worktree", _sibling, member=["a"]),
    "stale-worktree": branch_state("stale-worktree", _stale, member=["a"]),
    "dirty-holder": branch_state("dirty-tree", _dirty_holder, member=["a"], branch=[BRANCH]),
}
for _first, _second, _outcome in PAIRS:
    for _swap in (False, True):
        _name = f"{_first}-and-{_second}" if not _swap else f"{_second}-and-{_first}"
        SHIP_CASES[f"parents-{_name}"] = pair_row(_first, _second, _outcome, _swap)


@pytest.mark.parametrize("name", list(SHIP_CASES))
def test_each_pull_request_state_is_reported_and_no_record_changes(name, lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    expected, offers_candidates = SHIP_CASES[name](fx)
    before = revisions(lore, fx.ids)
    rc, fields, captured, out_dir = ship_run(fx, capsys, tmp_path)
    assert rc == 0, captured.err
    for key, values in expected.items():
        assert fields.get(key) == values, (key, fields)
    assert (out_dir / "slice-inputs.json").exists() == offers_candidates
    assert revisions(lore, fx.ids) == before
    assert SECRET not in captured.out + captured.err
    assert HOSTILE_FILE not in captured.out and HOSTILE_BRANCH not in captured.out
    leaked = [line for line in captured.out.splitlines() if str(fx.tmp) in line]
    assert not [line for line in leaked if not line.startswith(("worktree: ", "inputs: "))]


def test_the_sibling_worktree_refusal_names_the_worktree_holding_the_branch(lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    _sibling(fx)
    fx.done("alpha slice", BRANCH)
    _, fields, _, _ = ship_run(fx, capsys, tmp_path)
    assert fields["worktree"] == [str((fx.tmp / "outside").resolve())]


def test_a_refusal_prints_the_detail_line_naming_the_member_and_branch_and_no_remedy(lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    _dirty_holder(fx)
    fx.done("alpha slice", BRANCH)
    _, fields, _, _ = ship_run(fx, capsys, tmp_path)
    expected = f"member a, branch {BRANCH}: the member has the branch checked out with tracked changes"
    assert fields["detail"] == [expected]
    assert "remedy" not in fields


def test_a_refused_prepare_result_stores_the_pinned_fields_under_their_names(lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    fx.forge({BRANCH: [{"state": "bogus", "number": 7, "head": {}}]})
    _, _, captured, _ = ship_run(fx, capsys, tmp_path)
    run_root = tmp_path / "run"
    run_root.mkdir()
    slice_steps._store(SimpleNamespace(root=run_root), "prepare", "refused", slice_steps._fields(captured.out))
    stored = json.loads((run_root / "prepare-result.json").read_text())["fields"]
    assert {k: stored[k] for k in ("reason-code", "detail-code", "member", "branch", "repo", "number")} == {
        "reason-code": ["pr-unreadable"], "detail-code": ["bad-state"], "member": ["a"], "branch": [BRANCH],
        "repo": ["o/a"], "number": ["7"]}


@pytest.mark.parametrize("reverse", [False, True], ids=["listed-by-id", "listed-in-reverse"])
def test_the_deciding_parent_is_the_first_by_id_whatever_order_the_parents_are_listed_in(
    lore, capsys, tmp_path, monkeypatch, reverse
):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", BRANCH, "AC1")
    fx.done("beta slice", BRANCH2, "AC2")
    fx.forge({BRANCH: [cap("open", 0)], BRANCH2: [cap("open", 1)]})
    listed = prep.sp.slice_parents
    monkeypatch.setattr(prep.sp, "slice_parents", lambda *a, **k: listed(*a, **k)[:: -1 if reverse else 1])
    _, fields, _, _ = ship_run(fx, capsys, tmp_path)
    assert (fields["parent"], fields["number"], fields["others"]) == (["task/alpha-slice"], ["15306"], ["1"])


@pytest.mark.parametrize("outcome,number", [("pr-open", "15306"), ("pr-closed", "15303")])
def test_a_stored_prepare_result_carries_the_deciding_pull_request_under_its_field_names(
    lore, capsys, tmp_path, outcome, number
):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    fx.forge({BRANCH: [cap(outcome.removeprefix("pr-"))]})
    _, _, captured, _ = ship_run(fx, capsys, tmp_path)
    run_root = tmp_path / "run"
    run_root.mkdir()
    slice_steps._store(SimpleNamespace(root=run_root), "prepare", outcome, slice_steps._fields(captured.out))
    stored = json.loads((run_root / "prepare-result.json").read_text())["fields"]
    assert {k: stored[k] for k in ("parent", "branch", "repo", "number", "others")} == {
        "parent": ["task/alpha-slice"], "branch": [BRANCH], "repo": ["o/a"], "number": [number], "others": ["0"]}


def test_an_unshipped_prepare_result_stores_no_repo_or_number(lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    _, _, captured, _ = ship_run(fx, capsys, tmp_path)
    run_root = tmp_path / "run"
    run_root.mkdir()
    slice_steps._store(SimpleNamespace(root=run_root), "prepare", "unshipped", slice_steps._fields(captured.out))
    stored = json.loads((run_root / "prepare-result.json").read_text())["fields"]
    assert stored["parent"] == ["task/alpha-slice"] and stored["branch"] == [BRANCH]
    assert not {"repo", "number", "others"} & set(stored)


def test_two_done_parents_spend_one_budget_and_the_second_is_never_asked(lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", BRANCH, "AC1")
    fx.done("beta slice", BRANCH2, "AC2")
    fx.forge({BRANCH: [cap("merged")], BRANCH2: [cap("merged")]}, cost=300)
    _, fields, _, _ = ship_run(fx, capsys, tmp_path)
    assert (fields["reason-code"], fields["detail-code"], fields["repo"], fields["branch"]) == (
        ["forge-budget-spent"], ["budget-spent"], ["o/a"], [BRANCH2])
    assert len(fx.gh.calls) == 1


def test_a_refusal_on_the_first_parent_stops_the_pass_before_the_second_is_read(lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", BRANCH, "AC1")
    fx.done("beta slice", BRANCH2, "AC2")
    fx.forge({BRANCH: "not json", BRANCH2: [cap("open")]})
    _, fields, _, _ = ship_run(fx, capsys, tmp_path)
    assert (fields["outcome"], fields["branch"], len(fx.gh.calls)) == (["refused"], [BRANCH], 1)


@pytest.mark.parametrize("swap", [False, True], ids=["open-first", "open-second"])
def test_an_open_parent_beside_a_parent_with_an_unreadable_answer_refuses(swap, lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", BRANCH, "AC1")
    fx.done("beta slice", BRANCH2, "AC2")
    answers = [[cap("open")], "not json"]
    fx.forge(dict(zip((BRANCH, BRANCH2), answers[::-1] if swap else answers)))
    _, fields, _, _ = ship_run(fx, capsys, tmp_path)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["pr-unreadable"])


def test_a_done_parent_without_a_branch_label_is_skipped_with_a_note_and_the_outcome_is_as_before(
    lore, capsys, tmp_path
):
    fx = Fx(lore, tmp_path)
    one_member(fx)
    fx.done("alpha slice", None)
    _, fields, _, _ = ship_run(fx, capsys, tmp_path)
    assert (fields["outcome"], fields["candidates"], fields["note"]) == (
        ["candidates"], ["AC2, AC3"], ["no craft/branch label on task/alpha-slice, so its pull request was not read"])
    assert fx.gh.calls == []


def test_the_pull_request_gate_runs_before_the_reopen_write(lore, capsys, tmp_path):
    fx = Fx(lore, tmp_path, followups=FOLDED)
    one_member(fx)
    fx.done("alpha slice", BRANCH)
    fx.ids.append(seed_task(lore, "other slice", "**Value claim:** x.\n", "dropped", "the-spec"))
    fx.forge({BRANCH: [cap("open")]})
    before = revisions(lore, fx.ids)
    _, fields, _, _ = ship_run(fx, capsys, tmp_path, "--after-check")
    assert (fields["outcome"], revisions(lore, fx.ids)) == (["pr-open"], before)


def test_a_malformed_repo_argument_is_a_usage_error(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, err, _ = run(lore, capsys, tmp_path, "--repo", str(tmp_path / "no-such-dir"))
    assert (rc, fields, "invalid-arguments" in err) == (2, {}, True)



def _spec_entry(lore):
    import followups
    shown = json.loads(lore(["record", "show", "--json", "spec/the-spec"]).stdout)
    return followups.parse_followups(shown["body"])[0]


@pytest.mark.parametrize(
    "since,status,notes",
    [
        (None, ("open", None), None),
        ("2026-12-01", ("open", None), None),
        ("2026-01-01", ("dropped", "nowhere: stale: open since 2026-01-01, 338 days since"),
         ["expired: spec/the-spec#F1 | A deferred cleanup | open since 2026-01-01, 338 days since"]),
    ],
    ids=["unstamped", "fresh", "stale"],
)
def test_the_pass_stamps_and_expires_open_entries_and_shows_each_expiry_as_a_note(
    lore, capsys, tmp_path, since, status, notes
):
    entry = ENTRY.replace("  - status: open\n", f"  - status: open\n  - since: {since}\n") if since else ENTRY
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=entry))
    slice_parent(lore, status="done")
    rc, fields, err, _ = run(lore, capsys, tmp_path, "--after-check")
    expiry_notes = [n for n in fields.get("note", []) if n.startswith("expire")]
    assert (rc, fields["outcome"], expiry_notes) == (0, ["candidates"], notes or []), err
    got = _spec_entry(lore)
    assert ((got.status_kind, got.status_detail), got.since) == (status, date.fromisoformat(since or "2026-12-05"))


def test_a_failed_expiry_keeps_the_outcome_and_notes_its_reason_code(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    lore.inject(["record", "update"], stderr="boom")
    rc, fields, err, _ = run(lore, capsys, tmp_path, "--after-check")
    assert (rc, fields["outcome"], fields["note"]) == (0, ["candidates"], ["expire-stale: write-failed"]), err



def test_an_expiry_that_cannot_read_the_spec_keeps_the_outcome_and_notes_its_reason_code(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=STAMPED))
    found_work_reads = []

    def second_found_work_read(argv, stdin):
        if argv[:4] == ["record", "show", "spec/the-spec", "--json"] and argv[4:5] and argv[4].startswith("--vault="):
            found_work_reads.append(argv)
            return len(found_work_reads) == 2
        return False

    lore.inject(second_found_work_read, stderr="boom")
    rc, fields, err, _ = run(lore, capsys, tmp_path, "--after-check")
    assert (rc, fields["outcome"], fields["note"]) == (0, ["candidates"], ["expire-stale: spec-unreadable"]), err
