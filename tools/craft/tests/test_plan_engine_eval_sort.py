"""The sort of the plan eval cases is recorded in a table and the table names things that exist.

`evals/plan-engine-sort.md` maps each plan case that named the retired procedure to what became of it. A case that
is gone names the test or eval that now covers its behaviour, or says it was removed with unattended planning;
a case that was rewritten names the case that replaces it; a case kept names itself. The set of cases the
table must account for is the set that named the retired procedure, listed here from the sort's own brief.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN = REPO_ROOT / "tools/craft/plugins/craft"
SORT = PLUGIN / "evals/plan-engine-sort.md"
REMOVED = "removed with unattended plan"

SORTED_CASES = {
    "build-close-marks-folded-entries",
    "plan-amends-the-spec-on-an-answer-that-states-the-change",
    "plan-asks-before-a-found-work-call-that-changes-the-spec",
    "plan-asks-when-an-oversized-slice-has-no-stopping-point",
    "plan-keeps-an-earlier-run-section",
    "plan-narrowing-keeps-the-access-check-the-surface-needs",
    "plan-narrows-an-oversized-slice-and-shows-the-cut-at-approval",
    "plan-orders-tasks-by-phase-and-records-a-reviewability-claim",
    "plan-refuses-a-topic-unattended",
    "plan-restores-the-whole-slice-when-the-cut-is-rejected",
    "plan-step-7-keeps-migration-a-criterion-requires",
    "plan-step-7-suppresses-migration-on-a-prototype",
    "plan-without-request-is-not-unattended",
    "planner-narrows-an-oversized-slice-through-plans-procedure",
    "planning-builds-each-folded-entry-into-a-task-or-reopens-it",
    "unattended-plan-creates-only-the-missing-planned-children",
    "unattended-plan-narrows-an-oversized-slice",
    "unattended-plan-parks-a-correction-at-the-end",
    "unattended-plan-parks-a-spec-change",
    "unattended-plan-parks-an-oversized-slice-with-no-stopping-point",
    "unattended-plan-refuses-a-finished-block",
    "unattended-plan-refuses-an-outcome-less-block",
    "unattended-plan-reparks-an-unanswered-question",
    "unattended-plan-reparks-an-unmatched-answer",
    "unattended-plan-resumes-after-stuck",
    "unattended-plan-resumes-an-interrupted-run-on-request",
    "unattended-plan-resumes-with-an-answered-critical",
    "unattended-plan-takes-over-an-interrupted-block",
}


def _rows() -> dict[str, str]:
    """case -> the replacement cell, from every table row of the sort document."""
    rows = {}
    for line in SORT.read_text().splitlines():
        m = re.match(r"^\| `([a-z0-9-]+)` \| (.+?) \|$", line)
        if m:
            rows[m.group(1)] = m.group(2)
    return rows


def _test_exists(ref: str) -> bool:
    path, _, name = ref.partition("::")
    tree = ast.parse((REPO_ROOT / path).read_text())
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name for n in ast.walk(tree))


def _replacements(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def test_every_case_the_sort_covers_has_a_row():
    assert set(_rows()) == SORTED_CASES


@pytest.mark.parametrize("case", sorted(SORTED_CASES))
def test_a_cases_row_names_a_replacement_that_exists_or_says_it_was_removed_with_unattended_plan(case):
    cell = _rows()[case]
    refs = _replacements(cell)
    assert refs or cell == REMOVED, f"{case}: row names no replacement and does not say {REMOVED!r}"
    for ref in refs:
        if "::" in ref:
            assert _test_exists(ref), f"{case}: no test {ref}"
        else:
            assert (PLUGIN / "evals" / ref / "case.yaml").is_file(), f"{case}: no eval case {ref}"
