"""A spec's `## Decisions` section changes nothing any craft spec reader reports.

Every script that reads a spec body (on standard input, or through a parser another script imports) is run on a
filled spec body and again on the same body with a hostile `## Decisions` section, in each position the section can
take; the exit code, stdout and stderr (or the return value) must be equal. The completeness tests run against the
real scripts directory and against copies of it, so a script nobody classified turns this module red whatever it
imports.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from _decisions_guard_support import (  # noqa: E402
    HOSTILE_VARIANTS,
    IN_PROCESS,
    NOT_A_READER,
    SCRIPTS_DIR,
    STDIN,
    TABLE,
    Entry,
    hostile_section,
    unclassified,
)

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import followups  # noqa: E402
import markdown_section  # noqa: E402
import tier  # noqa: E402
import waiting  # noqa: E402

REV = "c" * 64
TODAY = "2026-11-03"

# ---------------------------------------------------------------------------
# Completeness: every file in the scripts directory is classified
# ---------------------------------------------------------------------------


def test_every_script_in_the_real_scripts_directory_is_classified():
    assert unclassified(SCRIPTS_DIR, TABLE) == []


def _copy_with_extra_script(tmp_path: Path) -> tuple[Path, dict[str, Entry], str]:
    copy = tmp_path / "scripts"
    shutil.copytree(SCRIPTS_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "brand_new_reader.py").write_text("print('hi')\n", encoding="utf-8")
    return copy, TABLE, "brand_new_reader.py"


def _real_dir_with_one_entry_removed(tmp_path: Path) -> tuple[Path, dict[str, Entry], str]:
    return SCRIPTS_DIR, {name: entry for name, entry in TABLE.items() if name != "candidate_set.py"}, "candidate_set.py"


@pytest.mark.parametrize("setup", [_copy_with_extra_script, _real_dir_with_one_entry_removed])
def test_a_script_with_no_table_entry_is_named(setup, tmp_path):
    scripts_dir, table, expected = setup(tmp_path)

    assert unclassified(scripts_dir, table) == [expected]


def test_a_not_a_reader_entry_with_a_blank_reason_is_named():
    table = dict(TABLE)
    table["wrap_gate.py"] = Entry(NOT_A_READER, "  ")

    assert unclassified(SCRIPTS_DIR, table) == ["wrap_gate.py"]


def test_a_table_entry_for_a_file_that_is_not_in_the_directory_is_named():
    table = dict(TABLE)
    table["gone_script.py"] = Entry(STDIN)

    assert unclassified(SCRIPTS_DIR, table) == ["gone_script.py"]


# ---------------------------------------------------------------------------
# The spec bodies
# ---------------------------------------------------------------------------

POSITIONS = ("after-maturity", "between-criteria-and-interfaces", "after-slices", "last")

_PROBLEM = """\
# Spec

## Problem

Something is missing.
"""

_MATURITY = """\
## Maturity

- trailhead: production

## Stage

- Current: Prove — nobody uses it yet
- Since: 2026-11-01
"""

_CRITERIA = """\
## Acceptance Criteria

- **AC1.** A client creating a user gets a response confirming it. *Verified by: automated assertion.* *Stage: Prove.*
  - the response arrives within a second
- **AC2.** A reviewer can read the result on the page. *Verified by: design doc review.* *Stage: Use.*
"""

_INTERFACES = """\
## Required Interfaces

A boundary the criteria need.
"""

_SLICES = """\
## Slices

- **First slice** — a value claim. (`task/alpha`, closed 2026-01-01, covers AC1)
"""

_WAITING = """\
## Waiting

- **AC2.** pending check — task/beta
  - check: the page shows the result
  - how: open the page and look
  - changed behaviour: no
  - 2026-11-02 waiting: set by the slice
{waiting_extra}"""

_FOLLOWUPS = """\
## Follow-ups

- **F1.** A loose end
  - status: open
  - what: something is wrong
  - where: `a/b.py`
  - found: during review
{followup_extra}"""

# The section the hostile section follows, per position; "last" follows the final section.
_FOLLOWS = {
    "after-maturity": 1,
    "between-criteria-and-interfaces": 2,
    "after-slices": 4,
    "last": 6,
}

_WAITING_SET_ASIDE = f"\n- **AC1.** set aside\n  - waits on: the vendor release\n  - {TODAY} waiting: blocked\n"
_FOLLOWUP_TWO = (
    "\n- **F2.** Another loose end\n"
    "  - status: open\n"
    "  - what: something else is wrong\n"
    "  - where: `c/d.py`\n"
    "  - found: during review\n"
)


def body(
    decisions: str | None = None,
    position: str = POSITIONS[0],
    *,
    set_aside: bool = False,
    second_followup: bool = False,
    before_decisions: str | None = None,
) -> str:
    """The filled spec body, with `decisions` placed after the section `position` names (absent when None).

    `before_decisions` is a block placed where the section would go, whether or not the section is there.
    """
    parts = [
        _PROBLEM,
        _MATURITY,
        _CRITERIA,
        _INTERFACES,
        _SLICES,
        _WAITING.format(waiting_extra=_WAITING_SET_ASIDE if set_aside else ""),
        _FOLLOWUPS.format(followup_extra=_FOLLOWUP_TWO if second_followup else ""),
    ]
    inserted = [block for block in (before_decisions, decisions) if block is not None]
    at = _FOLLOWS[position] + 1
    return "\n".join(parts[:at] + inserted + parts[at:])


# ---------------------------------------------------------------------------
# The drivers: one per way a reader is run
# ---------------------------------------------------------------------------


def _run(script: str, args: list[str], stdin: str, env: dict[str, str] | None = None):
    done = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script), *args],
        input=stdin.encode("utf-8"),
        capture_output=True,
        timeout=60,
        env={**os.environ, **(env or {})},
    )
    return (done.returncode, done.stdout, done.stderr)


def _attempt(call):
    try:
        return ("returned", call())
    except Exception as exc:  # the type and message are part of the result
        return ("raised", type(exc).__name__, str(exc))


def _maturity_block(text: str) -> str:
    lines = text.split("\n")
    start = lines.index("## Maturity")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    return "\n".join(lines[start:end]) + "\n"


def _criteria_state(tmp: Path) -> list[str]:
    path = tmp / "criteria-state.json"
    path.write_text(json.dumps({"record": "spec/n", "declared": ["AC1", "AC2"], "removed": []}), encoding="utf-8")
    return ["--criteria-state", str(path)]


def _parent_coverage(tmp: Path) -> list[str]:
    path = tmp / "parents.json"
    path.write_text(json.dumps({"alpha": {"covers": "AC1"}}), encoding="utf-8")
    return ["--parent-coverage", str(path)]


def _gate_with_prior(script: str, prior: str, proposed: str, tmp: Path):
    path = tmp / "prior.json"
    path.write_text(
        json.dumps({"kind": "spec", "name": "n", "body": prior, "revision": REV, "layer": "personal"}),
        encoding="utf-8",
    )
    return _run(script, ["--prior", str(path)], proposed, {"CRAFT_WAITING_GATE_TODAY": TODAY})


def _gate_pair(script: str, **change):
    """A write gate is given the body read before the write and the body proposed after it; both carry the section."""

    def drive(decisions, position, tmp):
        return _gate_with_prior(script, body(decisions, position), body(decisions, position, **change), tmp)

    return drive


def _plain(script: str, args: list[str] | None = None, stdin_of=lambda text: text):
    def drive(decisions, position, tmp):
        return _run(script, args or [], stdin_of(body(decisions, position)))

    return drive


def _in_process(call):
    def drive(decisions, position, tmp):
        return _attempt(lambda: call(body(decisions, position)))

    return drive


def _drive_with_tmp(script: str, args_of):
    def drive(decisions, position, tmp):
        return _run(script, args_of(tmp), body(decisions, position))

    return drive


_PARENT = (Path(__file__).parent / "fixtures" / "parent_all_observed.md").read_text(encoding="utf-8")


_UNATTENDED_RUN = """\
## Unattended run

**Outcome:** waiting

**Checkpoint:** the run stopped and waits on the vendor release

**Planned tasks:**
- Write the first slice
"""

# Where the section goes in a slice parent: after the body's first section, between the observations and the
# attestations, or last.
_PARENT_ANCHORS = {
    "after-maturity": "## Criterion observations",
    "between-criteria-and-interfaces": "## Operator attestations",
    "after-slices": "## Operator attestations",
}


def _observation(decisions, position, tmp):
    """The observation gate reads a slice parent's body, so the section goes into one."""
    parent = _PARENT
    if decisions is not None and position == "last":
        parent = parent.rstrip("\n") + "\n\n" + decisions
    elif decisions is not None:
        anchor = _PARENT_ANCHORS[position]
        parent = parent.replace(anchor, decisions + "\n" + anchor)
    return _run("observation_gate.py", [], parent)


def _run_block(decisions, position, tmp):
    """The run-block reader is given a body whose unattended run block sits right before the section."""
    return _run("run_block.py", [], body(decisions, position, before_decisions=_UNATTENDED_RUN))


def _criteria_section_lines(text: str) -> list[str]:
    """The lines the locator finds for the section; their indices move when a section is added before it."""
    lines, masked = markdown_section.split_body(text)
    start, end = markdown_section.section_range(lines, masked, "## Acceptance Criteria", "duplicate-heading")
    return lines[start:end]


# (script, case id) -> (driver, expected exit code of the run without the section)
DRIVERS = {
    ("criterion_gate.py", "default"): (_plain("criterion_gate.py"), 0),
    ("criterion_gate.py", "ready"): (_plain("criterion_gate.py", ["--ready"]), 0),
    ("covers_gate.py", "covers"): (_plain("covers_gate.py", ["--covers", "AC1"]), 0),
    ("covers_gate.py", "identifier-only-a-decision-mentions"): (_plain("covers_gate.py", ["--covers", "AC1,AC3"]), 1),
    ("candidate_set.py", "default"): (_drive_with_tmp("candidate_set.py", _criteria_state), 0),
    ("ledger_gate.py", "parent-coverage"): (_drive_with_tmp("ledger_gate.py", _parent_coverage), 0),
    ("maturity_stamp.py", "default"): (_plain("maturity_stamp.py"), 0),
    ("spec_stage.py", "check"): (_plain("spec_stage.py", ["check"]), 0),
    ("maturity_bars.py", "default"): (_plain("maturity_bars.py"), 0),
    ("migration_bar.py", "target-repo"): (_plain("migration_bar.py", ["--target-repo", "trailhead"]), 0),
    ("observation_gate.py", "parent-body"): (_observation, 0),
    ("followups_gate.py", "prior"): (_gate_pair("followups_gate.py", second_followup=True), 0),
    ("waiting_gate.py", "prior"): (_gate_pair("waiting_gate.py", set_aside=True), 0),
    ("edge_confirmations.py", "maturity-block"): (_plain("edge_confirmations.py", stdin_of=_maturity_block), 0),
    ("run_block.py", "unattended-block"): (_run_block, 0),
    ("tier.py", "stated"): (_in_process(tier.stated), None),
    ("waiting.py", "parse_waiting"): (_in_process(waiting.parse_waiting), None),
    ("followups.py", "parse_followups"): (_in_process(followups.parse_followups), None),
    ("markdown_section.py", "section_range"): (
        _in_process(_criteria_section_lines),
        None,
    ),
    ("markdown_section.py", "excise_section"): (
        _in_process(lambda text: markdown_section.excise_section(text, "## Decisions", "duplicate-heading")),
        None,
    ),
    ("markdown_section.py", "has_section"): (
        _in_process(lambda text: markdown_section.has_section(text, "## Follow-ups", "duplicate-heading")),
        None,
    ),
    ("markdown_section.py", "section_is_last"): (
        _in_process(lambda text: markdown_section.section_is_last(text, "## Acceptance Criteria", "duplicate-heading")),
        None,
    ),
}


def _guarded_rows():
    rows = []
    for name, entry in sorted(TABLE.items()):
        if entry.kind not in (STDIN, IN_PROCESS):
            continue
        cases = [case for (script, case) in DRIVERS if script == name]
        for case in cases or [None]:
            rows.append(pytest.param(name, case, id=f"{name}::{case}"))
    guarded = {row.values[0] for row in rows}
    for script, case in sorted(DRIVERS):
        if script not in guarded:
            rows.append(pytest.param(script, case, id=f"{script}::{case}"))
    return rows


def test_the_hostile_section_carries_the_pinned_sentences_and_shapes():
    listed = hostile_section("listed")
    assert "- **D1.** " in listed and " → AC1, AC2" in listed
    assert "Dropped — " in listed and "[withheld]" in listed and "AC3" in listed and "`parse_entries()`" in listed
    assert "`## Slices`" in listed
    assert "None settled in this brainstorm." in hostile_section("none-settled")
    planner = hostile_section("planner-form")
    assert planner.split("\n")[2] == "The operator has not confirmed this list."
    assert "- **D1.** " in planner
    shaped = hostile_section("reader-shaped")
    assert "- **AC3.** " in shaped and "- **AC3** — " in shaped and "- **F9.** " in shaped and "- other: " in shaped


@pytest.mark.parametrize("position", POSITIONS)
@pytest.mark.parametrize("variant", HOSTILE_VARIANTS)
@pytest.mark.parametrize("script,case", _guarded_rows())
def test_a_decisions_section_leaves_each_reader_s_result_unchanged(script, case, variant, position, tmp_path):
    assert case is not None, f"{script} is classed as a guarded reader but has no driver"
    assert script in TABLE and TABLE[script].kind in (STDIN, IN_PROCESS), (
        f"{script} has a driver but is not classed as a stdin or in-process reader"
    )
    drive, baseline_exit = DRIVERS[(script, case)]
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    without = drive(None, position, tmp_path / "a")
    with_section = drive(hostile_section(variant), position, tmp_path / "b")

    if baseline_exit is not None:
        assert without[0] == baseline_exit, f"the baseline run did not exercise {script}: {without}"
    else:
        assert without[0] == "returned", f"the baseline call did not exercise {script}: {without}"
    assert with_section == without
