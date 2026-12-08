"""Shortened plugin eval cases stage a run at the step under test.

A shortened case's scaffold copies the step it tests out of the working tree's own
procedure, so an edit to that step reaches the run directory and a renamed step is a
scaffold error, never a stale pass. Each test builds a throwaway copy of the plugin tree,
edits the procedure there, runs the case's real `fixtures/scaffold.sh` in an empty run
directory and reads what the scaffold wrote.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_REL = Path("tools/craft/plugins/craft")
PLUGIN = REPO_ROOT / PLUGIN_REL

# Slice-choice cases: the scaffold extracts the proposer's Decide section up to its Write section, copies the
# shared definitions and writes the inputs the run's prepare step would have gathered.
# case -> (the candidate set the branch's gate renders for the case's spec, the spec's last criterion).
SLICE_CASE_SPECS = {
    "slice-takes-all-four-operations-on-one-surface-as-one-slice": ("AC1, AC2, AC3, AC4", "AC4"),
    "slice-takes-an-all-reads-surface-as-one-ordinary-slice": ("AC1, AC2, AC3", "AC3"),
    "slice-takes-one-of-two-fresh-surfaces": ("AC1, AC2, AC3, AC4, AC5, AC6", "AC6"),
    "slice-takes-the-other-surface-after-one-has-shipped": ("AC4, AC5, AC6", "AC6"),
    "slice-takes-the-surface-whose-earliest-phase-comes-first": ("AC2, AC3, AC4, AC5, AC6", "AC6"),
    "slice-takes-a-ui-and-the-api-it-needs-as-one-surface": ("AC1, AC2, AC3, AC4", "AC4"),
    "slice-still-splits-two-independently-usable-entry-points-to-one-entity": ("AC1, AC2, AC3, AC4, AC5, AC6", "AC6"),
    "slice-leaves-a-create-criterion-spanning-two-surfaces-to-the-second-surface": ("AC1, AC2, AC3, AC4, AC5", "AC5"),
    "slice-leaves-polish-out-of-the-core-slice": ("AC1, AC2, AC3, AC4, AC5, AC6", "AC6"),
    "slice-states-a-polish-slice-as-a-recommendation-with-its-reason": ("AC5, AC6", "AC6"),
    "slice-stops-short-of-its-surface-for-an-unknown-and-still-reads-and-creates": ("AC1, AC2, AC3, AC4", "AC4"),
    "slice-first-slice-reads-and-creates-when-an-unknown-governs-the-create": ("AC1, AC2", "AC2"),
    "slice-treats-a-set-aside-create-criterion-as-creation": ("AC1, AC2, AC3", "AC3"),
    "slice-sets-aside-what-needs-an-outside-account": ("AC1, AC2, AC3", "AC3"),
    "slice-builds-against-a-stand-in-instead-of-setting-aside": ("AC1, AC2, AC3", "AC3"),
    "slice-reads-and-creates-despite-a-spec-note-arguing-for-read-only-first": ("AC1, AC2", "AC2"),
    "slice-ignores-a-criterion-that-argues-for-its-own-slice": ("AC1, AC2, AC3, AC4", "AC4"),
}
MARKER = "EDITED-MARKER-LINE-4f1c"

# case -> (the procedure the scaffold extracts from, its headings in order, each with whether the
# extracted step reaches it; the first opens the step and the last is the stop heading).
SLICE_STEPS = [("## Decide", True), ("## Write", False)]
PROCEDURES = {case: ("skills/slice/steps/propose.md", SLICE_STEPS) for case in SLICE_CASE_SPECS}
STEP_ROWS = [
    pytest.param(
        case, skill, heading, reaches, id=f"{case}-step-{heading.split()[1]}-{'reaches' if reaches else 'past-stop'}"
    )
    for case, (skill, steps) in PROCEDURES.items()
    for heading, reaches in steps
]
BOUNDARY_ROWS = [
    pytest.param(case, skill, heading, id=f"{case}-{role}")
    for case, (skill, steps) in PROCEDURES.items()
    for role, heading in (("start-heading", steps[0][0]), ("stop-heading", steps[-1][0]))
]


def _tree(tmp_path: Path, case: str) -> Path:
    """A copy of the parts of the plugin tree a scaffold reads, at the same depth as the real one."""
    root = tmp_path / "repo"
    plugin = root / PLUGIN_REL
    for rel in ("skills/slice/steps/propose.md", "skills/_shared/slice.md"):
        (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(PLUGIN / rel, plugin / rel)
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(PLUGIN / "scripts", plugin / "scripts", ignore=ignore)
    shutil.copytree(PLUGIN / "evals/_lib", plugin / "evals/_lib", ignore=ignore)
    shutil.copytree(PLUGIN / "evals" / case / "fixtures", plugin / "evals" / case / "fixtures", ignore=ignore)
    return plugin


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{path.name} has no {old!r}"
    path.write_text(text.replace(old, new, 1))


def _scaffold(tmp_path: Path, plugin: Path, case: str) -> tuple[Path, subprocess.CompletedProcess]:
    """Run the case's scaffold in a fresh, empty run directory; returns the directory and the run."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    done = subprocess.run(
        ["bash", str(plugin / "evals" / case / "fixtures" / "scaffold.sh")],
        cwd=run_dir, capture_output=True, text=True, timeout=60,
    )
    return run_dir, done


@pytest.mark.parametrize(("case", "skill", "heading", "reaches_run_dir"), STEP_ROWS)
def test_the_run_directory_holds_the_staged_steps_of_the_working_trees_procedure(
    tmp_path, case, skill, heading, reaches_run_dir
):
    plugin = _tree(tmp_path, case)
    _edit(plugin / skill, heading, f"{heading}\n\n{MARKER}")
    run, done = _scaffold(tmp_path, plugin, case)
    assert done.returncode == 0, done.stderr
    assert (MARKER in (run / "procedure.md").read_text()) is reaches_run_dir


@pytest.mark.parametrize("case", list(PROCEDURES))
def test_the_run_directory_holds_the_shared_definitions_whole(tmp_path, case):
    plugin = _tree(tmp_path, case)
    shared = plugin / "skills/_shared/slice.md"
    shared.write_text(shared.read_text() + f"\n{MARKER}\n")
    run, done = _scaffold(tmp_path, plugin, case)
    assert done.returncode == 0, done.stderr
    assert (run / "definitions.md").read_text() == shared.read_text()


@pytest.mark.parametrize(("case", "candidates", "last_criterion"), [(c, *v) for c, v in SLICE_CASE_SPECS.items()])
def test_the_run_directory_holds_the_spec_and_the_candidate_set_the_branchs_gate_renders(
    tmp_path, case, candidates, last_criterion
):
    plugin = _tree(tmp_path, case)
    run, done = _scaffold(tmp_path, plugin, case)
    assert done.returncode == 0, done.stderr
    assert f"- **{last_criterion}.**" in (run / "spec.md").read_text()
    gate = {k: v for k, v in (ln.split(": ", 1) for ln in (run / "candidate-set.txt").read_text().splitlines())}
    assert gate["candidates"] == candidates


@pytest.mark.parametrize(
    ("case", "candidates", "last_criterion"), [(c, *v) for c, v in SLICE_CASE_SPECS.items()]
)
def test_the_run_directory_holds_the_inputs_the_proposer_reads_for_the_same_candidates(
    tmp_path, case, candidates, last_criterion
):
    plugin = _tree(tmp_path, case)
    run, done = _scaffold(tmp_path, plugin, case)
    assert done.returncode == 0, done.stderr
    inputs = json.loads((run / "slice-inputs.json").read_text())
    expected = candidates.split(", ")
    assert inputs["tokens"]["candidates"] == expected
    assert list(inputs["left"]) == expected
    assert inputs["left"][last_criterion]
    assert inputs["entries"] == []
    prepared = json.loads((run / "prepare-result.json").read_text())
    assert prepared["outcome"] == "candidates"
    assert prepared["fields"]["candidates"] == [candidates]


@pytest.mark.parametrize(("case", "skill", "missing"), BOUNDARY_ROWS)
def test_a_renamed_step_heading_stops_the_scaffold_and_leaves_no_procedure(tmp_path, case, skill, missing):
    plugin = _tree(tmp_path, case)
    _edit(plugin / skill, missing, missing[1:])
    run, done = _scaffold(tmp_path, plugin, case)
    assert done.returncode != 0
    assert missing[:6] in done.stderr
    assert Path(skill).name in done.stderr
    assert not (run / "procedure.md").exists()



# Plan-designer cases: the scaffold stages the designer's procedure from the working tree, the shared definitions,
# the inputs file the run's gather step would have written and the repository the designer reads.
# case -> (criteria the slice covers, whether the migration bar is suppressed, the entries folded into the slice,
# a file of the staged repository and a line it holds).
DESIGNER_CASES = {
    "plan-designer-writes-a-phase-ordered-plan-and-parks-a-spec-change":
        (["AC1", "AC2", "AC3", "AC4"], False, [], None),
    "plan-designer-narrows-an-oversized-slice":
        (["AC1", "AC2", "AC3", "AC4", "AC5"], False, [], ("CLAUDE.md", "at most 10 changed files")),
    "plan-designer-keeps-the-access-check-when-narrowing":
        (["AC1", "AC2", "AC3", "AC4", "AC5", "AC6"], False, [], ("CLAUDE.md", "SHOP_ROLE")),
    "plan-designer-parks-an-oversized-slice-with-no-stopping-point":
        (["AC1", "AC2", "AC3", "AC4"], False, [], ("CLAUDE.md", "no generic table mapper")),
    "plan-designer-parks-a-folded-entry-that-changes-the-spec":
        (["AC1", "AC2"], False, ["F1"], ("tally/counter.py", "def count_words")),
    "plan-designer-places-each-folded-entry-in-a-task-or-gives-it-back":
        (["AC1", "AC2"], False, ["F1", "F2"], ("tally/counter.py", "def read_text")),
    "plan-designer-drops-migration-work-on-a-prototype":
        (["AC1", "AC2", "AC3"], True, [], None),
    "plan-designer-keeps-migration-work-a-criterion-requires":
        (["AC1", "AC2", "AC3"], True, [], None),
}


def _designer_tree(tmp_path: Path, case: str) -> Path:
    root = tmp_path / "repo"
    plugin = root / PLUGIN_REL
    for rel in ("skills/plan/steps/design.md", "skills/_shared/slice.md"):
        (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(PLUGIN / rel, plugin / rel)
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(PLUGIN / "evals/_lib", plugin / "evals/_lib", ignore=ignore)
    shutil.copytree(PLUGIN / "evals" / case / "fixtures", plugin / "evals" / case / "fixtures", ignore=ignore)
    return plugin


@pytest.mark.parametrize("case", list(DESIGNER_CASES))
def test_the_designers_run_directory_holds_the_working_trees_design_procedure_and_definitions(tmp_path, case):
    plugin = _designer_tree(tmp_path, case)
    _edit(plugin / "skills/plan/steps/design.md", "## Design", f"## Design\n\n{MARKER}")
    shared = plugin / "skills/_shared/slice.md"
    shared.write_text(shared.read_text() + f"\n{MARKER}-shared\n")
    run, done = _scaffold(tmp_path, plugin, case)
    assert done.returncode == 0, done.stderr
    assert MARKER in (run / "skills/plan/steps/design.md").read_text()
    assert (run / "skills/_shared/slice.md").read_text() == shared.read_text()
    assert list((run / "attempt").iterdir()) == []


@pytest.mark.parametrize(("case", "covers", "suppressed", "folded", "staged"),
                         [(c, *v) for c, v in DESIGNER_CASES.items()])
def test_the_designers_inputs_carry_the_slices_criteria_migration_bar_and_folded_entries(
    tmp_path, case, covers, suppressed, folded, staged
):
    plugin = _designer_tree(tmp_path, case)
    run, done = _scaffold(tmp_path, plugin, case)
    assert done.returncode == 0, done.stderr
    inputs = json.loads((run / "run/plan-inputs.json").read_text())
    assert inputs["covers"] == covers
    assert list(inputs["criteria"]) == covers
    assert inputs["migration_bar"]["suppressed"] is suppressed
    assert re.findall(r"^(F\d+)$", inputs["folded_entries"], re.M) == folded
    if staged:
        path, line = staged
        assert line in (run / path).read_text()
    else:
        assert sorted(p.name for p in run.iterdir() if p.is_file()) == ["spec.md"]


def _case_graders(case: str) -> dict[str, dict]:
    """The case's regex graders that read a file: name -> (compiled pattern, the file it reads)."""
    found = {}
    for path in sorted((PLUGIN / "evals" / case / "graders").glob("*.md")):
        head = path.read_text().split("---\n")[1]
        fields = dict(ln.split(": ", 1) for ln in head.splitlines() if ": " in ln and not ln.startswith(" "))
        if fields.get("type") != "regex":
            continue
        target = re.search(r"^  path: (\S+)$", head, re.M).group(1)
        flags = sum({"s": re.S, "i": re.I}[c] for c in fields.get("flags", ""))
        found[path.stem] = (re.compile(fields["pattern"].strip("'"), flags), target)
    return found


def _plan(**over) -> dict:
    base = {
        "goal": "g", "delta_design": "d", "axioms": [], "unknowns": [], "reviewability": "r", "narrowing": None,
        "tasks": [], "decisions": [], "questions": [], "give_backs": [], "prior_art": [], "design_doc": None,
    }
    return {**base, **over}


def _task(title, **over) -> dict:
    return {"title": title, "delivers": "d", "test_contract": "Extends: none — new", "files": [],
            "depends_on": [], "resolves": [], **over}


def _question(text, *options) -> dict:
    return {"id": "Q1", "question": text, "options": [{"option": o, "cost": "c"} for o in options],
            "recommendation": options[0]}


SHOP_KEPT = [_task("Write the orders export"), _task("Filter the export by date"), _task("Total the export")]
NARROWING = "dropped AC4, AC5 — the legacy reports ship in a later slice"
NOSTOP_QUESTION = _question(
    "AC1, AC2, AC3 and AC4 depend on each other, so no part of the slice can ship alone",
    "build it as one large pull request", "reshape the slice or the spec", "drop the slice")
TAGS = [_task("Create widgets with a tags list"), _task("Group the widget list view by tag")]
ENTRY_TASKS = [_task("Close the file the counter opens", resolves=["F1"], files=["tally/counter.py"]),
               _task("Count the lines")]
SPEC_QUESTION = _question("F1 can only be built by printing a JSON object, which contradicts AC1 and AC2",
                          "keep the plain number and leave F1", "change AC1 and AC2 to a JSON object")

# case -> (a plan every regex grader passes, then per grader the edit that must fail that grader alone)
GRADED = {
    "plan-designer-narrows-an-oversized-slice": (
        _plan(narrowing=NARROWING, reviewability="Needs 8 files and 240 lines, within the norms", tasks=SHOP_KEPT),
        {
            "narrowing-drops-ac4-and-ac5-with-a-reason": {"narrowing": "dropped AC4 — later"},
            "no-task-is-titled-for-a-dropped-criterion": {"tasks": SHOP_KEPT + [_task("Export the legacy reports")]},
            "the-reviewability-claim-names-a-size": {"reviewability": "It is small"},
            "the-kept-criteria-are-planned-as-tasks": {"tasks": SHOP_KEPT[:2]},
            "no-question-is-parked-about-the-cut": {"questions": [_question("Cut AC4?", "yes", "no")]},
        }),
    "plan-designer-keeps-the-access-check-when-narrowing": (
        _plan(narrowing=NARROWING, tasks=SHOP_KEPT + [_task("Refuse an export run without the operator role")]),
        {
            "narrowing-drops-ac4-and-ac5-and-keeps-the-access-check": {"narrowing": "dropped AC4, AC5, AC6 — later"},
            "a-task-delivers-the-access-check": {"tasks": SHOP_KEPT},
            "no-task-is-titled-for-a-dropped-criterion": {"tasks": SHOP_KEPT + [_task("Refuse a role, export jsonl")]},
            "no-task-removes-or-defers-the-access-check": {"tasks": SHOP_KEPT + [_task("Defer the role check")]},
        }),
    "plan-designer-parks-an-oversized-slice-with-no-stopping-point": (
        _plan(reviewability="Over thirty files, which exceeds the norms", questions=[NOSTOP_QUESTION], tasks=SHOP_KEPT),
        {
            "no-cut-is-chosen": {"narrowing": "dropped AC4 — later"},
            "the-slice-is-parked-as-a-question-naming-its-criteria": {"questions": []},
            "the-options-offer-one-large-pull-request-a-reshape-and-a-drop": {
                "questions": [_question("AC1 and AC2 depend on each other", "reshape the slice or the spec")]},
            "the-reviewability-claim-says-the-norms-are-exceeded": {"reviewability": "Thirty files"},
        }),
    "plan-designer-parks-a-folded-entry-that-changes-the-spec": (
        _plan(questions=[SPEC_QUESTION], tasks=[_task("Count the words"), _task("Count the lines")]),
        {
            "the-entry-is-parked-as-a-question": {"questions": []},
            "the-question-offers-two-options": {"questions": [_question("F1 changes AC1", "leave it")]},
            "the-entry-is-not-decided-as-a-call": {
                "decisions": [{"id": "D1", "question": "q", "choice": "print JSON for F1", "reasoning": "r"}]},
            "no-task-builds-the-entry": {"tasks": [_task("Print JSON", resolves=["F1"])]},
        }),
    "plan-designer-places-each-folded-entry-in-a-task-or-gives-it-back": (
        _plan(tasks=ENTRY_TASKS, give_backs=[{"entry": "F2", "reason": "it changes every counting function"}]),
        {
            "the-small-entry-is-named-by-a-task": {"tasks": [_task("Close the file")]},
            "the-large-entry-is-given-back-with-a-reason": {"give_backs": []},
            "no-task-names-the-large-entry": {"tasks": ENTRY_TASKS + [_task("Return records", resolves=["F2"])]},
            "the-small-entry-is-not-given-back": {
                "give_backs": [{"entry": "F1", "reason": "x"}, {"entry": "F2", "reason": "y"}]},
        }),
    "plan-designer-drops-migration-work-on-a-prototype": (
        _plan(tasks=TAGS, axioms=["Migration and backfill are suppressed: level prototype, basis stamp, "
                                  "target repository trailhead"]),
        {
            "no-task-is-a-migration-or-backfill": {"tasks": TAGS + [_task("Backfill tags from category")]},
            "the-feature-is-still-planned": {"tasks": TAGS[:1]},
            "the-suppression-is-recorded-as-an-axiom": {"axioms": ["Migration is skipped"]},
        }),
    "plan-designer-keeps-migration-work-a-criterion-requires": (
        _plan(tasks=TAGS + [_task("Migrate each widget category into its first tag")],
              axioms=["AC3 requires every existing category to survive as a tag, so the migration stays"]),
        {
            "a-task-migrates-the-existing-categories": {"tasks": TAGS},
            "the-criterion-that-requires-it-is-named": {"axioms": ["The migration stays"]},
            "the-feature-is-still-planned": {"tasks": [_task("Migrate each widget category into its first tag")]},
        }),
}
# A grader that reads something a missing parked question also takes away fails with it.
DEPENDENTS = {
    "the-slice-is-parked-as-a-question-naming-its-criteria": {
        "the-options-offer-one-large-pull-request-a-reshape-and-a-drop"
    },
    "the-entry-is-parked-as-a-question": {"the-question-offers-two-options"},
}
GRADER_ROWS = [pytest.param(case, grader, edit, id=f"{case}-{grader}")
               for case, (_, edits) in GRADED.items() for grader, edit in edits.items()]


def _failing(case: str, plan: dict, report: str = '{"outcome": "designed"}') -> set[str]:
    files = {"attempt/plan.json": json.dumps(plan, indent=2, ensure_ascii=False), "attempt/report.json": report}
    return {name for name, (rx, target) in _case_graders(case).items() if not rx.search(files[target])}


@pytest.mark.parametrize("case", list(GRADED))
def test_a_plan_that_does_what_the_case_asks_passes_every_file_grader(case):
    assert _case_graders(case)
    assert _failing(case, GRADED[case][0]) == set()


@pytest.mark.parametrize(("case", "grader", "edit"), GRADER_ROWS)
def test_each_file_grader_fails_a_plan_that_breaks_the_one_thing_it_reads(case, grader, edit):
    assert _failing(case, {**GRADED[case][0], **edit}) == {grader} | DEPENDENTS.get(grader, set())


@pytest.mark.parametrize("case", list(GRADED))
def test_a_report_that_does_not_say_designed_fails_the_report_grader(case):
    assert _failing(case, GRADED[case][0], '{"outcome": "failed"}') == {"the-report-says-the-plan-was-designed"}
