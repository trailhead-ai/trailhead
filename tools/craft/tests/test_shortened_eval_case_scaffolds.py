"""Shortened plugin eval cases stage a run at the step under test.

A shortened case's scaffold copies the step it tests out of the working tree's own
procedure, so an edit to that step reaches the run directory and a renamed step is a
scaffold error, never a stale pass. Each test builds a throwaway copy of the plugin tree,
edits the procedure there, runs the case's real `fixtures/scaffold.sh` in an empty run
directory and reads what the scaffold wrote.
"""

from __future__ import annotations

import json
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
# The plan case stages plan step 7 and writes the spec and the slice parent as plain files.
PLAN_CASE = "plan-orders-tasks-by-phase-and-records-a-reviewability-claim"

MARKER = "EDITED-MARKER-LINE-4f1c"

# case -> (the procedure the scaffold extracts from, its headings in order, each with whether the
# extracted step reaches it; the first opens the step and the last is the stop heading).
SLICE_STEPS = [("## Decide", True), ("## Write", False)]
PLAN_STEPS = [("### 7. Define Tasks", True), ("### 8. Write the Plan", False)]
PROCEDURES = {case: ("skills/slice/steps/propose.md", SLICE_STEPS) for case in SLICE_CASE_SPECS}
PROCEDURES[PLAN_CASE] = ("skills/plan/SKILL.md", PLAN_STEPS)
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
    for rel in ("skills/slice/steps/propose.md", "skills/plan/SKILL.md", "skills/_shared/slice.md"):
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


def test_the_plan_case_run_directory_holds_the_spec_in_reverse_phase_order_and_the_slice_parent(tmp_path):
    plugin = _tree(tmp_path, PLAN_CASE)
    run, done = _scaffold(tmp_path, plugin, PLAN_CASE)
    assert done.returncode == 0, done.stderr
    spec = (run / "spec.md").read_text()
    order = [spec.index(f"- **AC{n}.**") for n in (1, 2, 3, 4)]
    assert order == sorted(order)
    verbs = [spec[at:].splitlines()[0].split("The tool ")[1].split()[0] for at in order]
    assert verbs == ["deletes", "edits", "lists", "adds"]
    parent = (run / "parent.md").read_text()
    assert "**Covers:** AC1, AC2, AC3, AC4" in parent
    assert "**Value claim:**" in parent
    bar = (run / "migration-bar.txt").read_text()
    assert bar.startswith("migration-bar: (level: production)")
