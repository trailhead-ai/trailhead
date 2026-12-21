"""`scripts/suite-budget-gate` over the records `scripts/suite-time-report --record` writes.

Each case writes the JUnit XML a CI leg's pytest run would write, records it through the real
suite-time-report, and runs the real gate over the records, as the workflow's budget job does.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from .test_suite_time_report import _case, _xml

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REPORT = _REPO_ROOT / "scripts" / "suite-time-report"
_GATE = _REPO_ROOT / "scripts" / "suite-budget-gate"
_AREAS = ("trailhead/tests", "tools/lore/tests")


def _record(records: Path, leg: str, tier: str, wall: float, budget: float, cases: list[str]) -> None:
    records.mkdir(exist_ok=True)
    xml = records.parent / f"{leg}.xml"
    xml.write_text(_xml(cases, wall), encoding="utf-8")
    area_args = [x for a in _AREAS for x in ("--area", a)]
    subprocess.run(
        [sys.executable, str(_REPORT), str(xml), *area_args, "--tier", tier, "--budget", str(budget),
         "--record", str(records / f"{leg}.json")],
        capture_output=True, text=True, timeout=60, check=True,
    )


def _gate(records: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_GATE), str(records), *args], capture_output=True, text=True, timeout=60
    )


@pytest.mark.parametrize(
    ("walls", "fails"),
    [
        ((61.0, 61.0, 61.0), True),
        ((61.0, 60.0, 61.0), False),
        ((61.0, 59.0, 61.0), False),
        ((59.0, 59.0, 59.0), False),
    ],
)
def test_a_job_fails_only_when_every_leg_is_over_its_budget(tmp_path, walls, fails):
    records = tmp_path / "records"
    for i, wall in enumerate(walls):
        _record(records, f"lore-py{i}", "lore", wall, 60.0, [_case("t", 1.0, "tools/lore/tests/test_a.py")])
    _record(records, "rest-py0", "rest", 10.0, 60.0, [_case("t", 1.0)])
    result = _gate(records)
    assert result.returncode == (1 if fails else 0), result.stdout + result.stderr
    assert ("lore" in result.stderr and "every leg" in result.stderr) == fails


def test_the_summary_counts_each_tool_once_across_jobs_and_legs(tmp_path):
    records = tmp_path / "records"
    lore = [
        _case("a", 2.0, "tools/lore/tests/test_a.py"),
        _case("b", 1.0, "tools/lore/tests/test_b.py"),
        _case("c", 0.0, "tools/lore/tests/test_c.py", outcome="skipped"),
    ]
    for leg in ("lore-py311", "lore-py312"):
        _record(records, leg, "lore", 30.0, 60.0, lore)
    _record(records, "seam-py311", "seam_real", 30.0, 60.0, [
        _case("d", 4.0, "tools/lore/tests/test_d.py"),
        _case("e", 5.0, "trailhead/tests/test_e.py"),
    ])
    summary = tmp_path / "summary.md"
    result = _gate(records, "--summary", str(summary))
    assert result.returncode == 0, result.stdout + result.stderr
    rows = {line.split("|")[1].strip(): [c.strip() for c in line.split("|")[2:-1]]
            for line in summary.read_text(encoding="utf-8").splitlines() if line.startswith("| ")}
    assert rows["lore"] == ["3", "1", "7.0"]
    assert rows["trailhead"] == ["1", "0", "5.0"]


def test_no_records_exits_two_naming_the_directory(tmp_path):
    (tmp_path / "records").mkdir()
    result = _gate(tmp_path / "records")
    assert result.returncode == 2
    assert "records" in result.stderr
