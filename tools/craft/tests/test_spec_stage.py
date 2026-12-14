"""Tests for the spec stage reader.

A spec names its feature's current stage (prove, use or harden) and the day that stage started in its
`## Stage` section, and tags each acceptance criterion with the stage it is needed at. The reader is
what brainstorm certifies a drafted spec with, and what the follow-up expiry reads a stage's start from.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
SCRIPTS = REPO_ROOT / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import spec_stage  # noqa: E402


def _spec(stage_lines: str, criteria: str) -> str:
    return (
        "# A spec\n\n## Problem\n\nIt hurts.\n\n"
        f"## Stage\n\n{stage_lines}\n\n"
        f"## Acceptance Criteria\n\n{criteria}\n\n## Non-Goals\n\nNone.\n"
    )


STAGE = (
    "- Current: Prove — nobody uses it yet\n"
    "- Since: 2026-12-14\n"
    "- First version: a rules file loaded into memory\n"
    "- Skips: per-client storage, eval gates\n"
    "- Shortcuts:\n"
    "  - rules are read once at start"
)
CRITERIA = (
    "- **AC1.** A session reads the rules. *Verified by: automated assertion.* *Stage: Prove.*\n"
    "- **AC2.** Each client keeps its own rules. *Verified by: automated assertion.* *Stage: Use.*"
)


@pytest.mark.parametrize(
    ("current", "since", "expected"),
    [
        ("Prove — new", "2026-12-14", ("prove", date(2026, 12, 14))),
        ("use — people rely on it", "2027-01-02", ("use", date(2027, 1, 2))),
        ("HARDEN", "2027-03-31", ("harden", date(2027, 3, 31))),
    ],
)
def test_reads_the_current_stage_and_the_day_it_started(current, since, expected):
    body = _spec(f"- Current: {current}\n- Since: {since}", CRITERIA)
    stage = spec_stage.read_stage(body)
    assert (stage.current, stage.since) == expected


def test_a_spec_with_no_stage_section_has_no_stage():
    body = "# A spec\n\n## Acceptance Criteria\n\n" + CRITERIA + "\n"
    assert spec_stage.read_stage(body) is None


def test_a_stage_heading_inside_a_fence_is_not_the_section():
    body = "# A spec\n\n```\n## Stage\n- Current: Prove\n- Since: 2026-12-14\n```\n"
    assert spec_stage.read_stage(body) is None


def test_a_current_line_quoted_in_a_fence_inside_the_section_is_not_read():
    lines = "- Current: Use — real users\n- Since: 2027-01-02\n\n```\n- Current: Prove\n```"
    assert spec_stage.read_stage(_spec(lines, CRITERIA)).current == "use"


@pytest.mark.parametrize(
    ("stage_lines", "code"),
    [
        ("- Since: 2026-12-14", "malformed-current"),
        ("- Current: Ship — soon\n- Since: 2026-12-14", "invalid-stage"),
        ("- Current: Prove", "malformed-since"),
        ("- Current: Prove\n- Since: 2026-02-30", "malformed-since"),
        ("- Current: Prove\n- Current: Use\n- Since: 2026-12-14", "malformed-current"),
    ],
)
def test_a_malformed_stage_section_is_refused_with_its_reason(stage_lines, code):
    with pytest.raises(spec_stage.StageError) as err:
        spec_stage.read_stage(_spec(stage_lines, CRITERIA))
    assert err.value.reason_code == code


def test_a_second_stage_heading_is_refused():
    body = _spec(STAGE, CRITERIA) + "\n## Stage\n\n- Current: Use\n- Since: 2027-01-01\n"
    with pytest.raises(spec_stage.StageError) as err:
        spec_stage.read_stage(body)
    assert err.value.reason_code == "duplicate-section"


def test_reads_each_criterion_s_stage_tag_and_none_where_it_has_none():
    criteria = CRITERIA + "\n- **AC3.** It survives a restart. *Verified by: manual check.*"
    assert spec_stage.criterion_stages(_spec(STAGE, criteria)) == {"AC1": "prove", "AC2": "use", "AC3": None}


@pytest.mark.parametrize(
    ("tag", "code"),
    [
        ("*Stage: Later.*", "invalid-criterion-stage"),
        ("*Stage: Prove.* *Stage: Use.*", "duplicate-criterion-stage"),
    ],
)
def test_a_bad_criterion_tag_is_refused(tag, code):
    criteria = f"- **AC1.** A session reads the rules. *Verified by: automated assertion.* {tag}"
    with pytest.raises(spec_stage.StageError) as err:
        spec_stage.criterion_stages(_spec(STAGE, criteria))
    assert err.value.reason_code == code


@pytest.mark.parametrize(
    ("entry", "current", "later"),
    [("use", "prove", True), ("harden", "use", True), ("prove", "prove", False), ("prove", "use", False)],
)
def test_a_stage_is_later_only_when_it_comes_after_the_current_one(entry, current, later):
    assert spec_stage.is_later(entry, current) is later


def _check(body: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "spec_stage.py"), "check"],
        input=body, capture_output=True, text=True, check=False,
    )


def test_check_certifies_a_staged_spec_with_every_criterion_tagged():
    result = _check(_spec(STAGE, CRITERIA))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "stage: prove since 2026-12-14"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("# A spec\n\n## Acceptance Criteria\n\n" + CRITERIA + "\n", "section-absent"),
        (
            _spec(STAGE, CRITERIA + "\n- **AC3.** It survives a restart. *Verified by: manual check.*"),
            "criterion-untagged",
        ),
        (_spec("- Current: Prove", CRITERIA), "malformed-since"),
        ("# A spec\n\n## Stage\n\n" + STAGE + "\n", "criteria-absent"),
    ],
)
def test_check_refuses_a_spec_it_cannot_certify(body, code):
    result = _check(body)
    assert result.returncode == 2
    assert f"reason-code: {code}" in result.stderr


def test_check_names_every_untagged_criterion():
    criteria = (
        "- **AC1.** A session reads the rules. *Verified by: automated assertion.*\n"
        "- **AC2.** Each client keeps its own rules. *Verified by: automated assertion.* *Stage: Use.*\n"
        "- **AC3.** It survives a restart. *Verified by: manual check.*"
    )
    result = _check(_spec(STAGE, criteria))
    assert "AC1, AC3" in result.stderr
