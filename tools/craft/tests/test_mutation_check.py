"""Tests for mutation_check.py — the helper the executor runs a mutation check through.

Each test runs the script as a subprocess against a fixture project under tmp_path,
the way test_footprint_guard.py runs its guard. The fixture project is a one-function
module (calc.py), a unittest file, and a runner.py that logs every run to runs.log and
misbehaves (crash, hang, rewrite the target, list TMPDIR) on marker text in calc.py.

Exit-code contract:
  0 -> every mutation went red and the file was restored
  1 -> a mutation stayed green (the file is still restored)
  2 -> fail-closed: bad spec, failing clean baseline, refused edit, crash, timeout,
       restore or concurrency failure
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
HELPER = REPO_ROOT / "plugins" / "craft" / "scripts" / "mutation_check.py"

CALC = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"

TEST_CALC = """import unittest

from calc import add


class CalcTest(unittest.TestCase):
    def test_adds(self):
        self.assertEqual(add(2, 3), 5)


if __name__ == "__main__":
    unittest.main()
"""

RUNNER = """import json
import os
import signal
import sys
import time
import unittest
from pathlib import Path

calc = Path("calc.py").read_text()
tmpdir = Path(os.environ["TMPDIR"])
snapshot = {
    d.name: {f.name: f.read_text() for f in d.iterdir()} for d in tmpdir.iterdir() if d.is_dir()
}
with open("runs.log", "a") as log:
    log.write(json.dumps({"calc": calc, "tmpdir": snapshot}) + "\\n")
if "CRASH" in calc:
    os.kill(os.getpid(), signal.SIGKILL)
if "HANG" in calc:
    time.sleep(60)
if "TAMPER" in calc:
    Path("calc.py").write_text("# rewritten by someone else\\n")
suite = unittest.defaultTestLoader.loadTestsFromName("test_calc")
result = unittest.TextTestRunner(stream=sys.stdout).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def _project(tmp_path: Path) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "calc.py").write_text(CALC)
    (proj / "test_calc.py").write_text(TEST_CALC)
    (proj / "runner.py").write_text(RUNNER)
    (tmp_path / "tmp").mkdir()
    return proj


def _mutation(mid: str = "M1", old: str = "a + b", new: str = "a - b", test: str = "test_calc.py::CalcTest::test_adds") -> dict:
    return {"id": mid, "kind": "revert", "old": old, "new": new, "expected_test": test}


def _spec(mutations: list[dict], timeout: int = 30) -> dict:
    return {
        "file": "calc.py",
        "test_command": [sys.executable, "runner.py"],
        "timeout": timeout,
        "mutations": mutations,
    }


def _run(tmp_path: Path, spec: dict, *extra: str, stdin: str | None = None, spec_arg: str | None = None):
    proj = tmp_path / "proj"
    env = {**os.environ, "TMPDIR": str(tmp_path / "tmp")}
    if spec_arg is None:
        spec_path = tmp_path / "spec.json"
        spec_path.write_text(json.dumps(spec))
        spec_arg = str(spec_path)
    r = subprocess.run(
        [sys.executable, str(HELPER), spec_arg, *extra],
        cwd=proj,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
    )
    assert "can't open file" not in r.stderr, r.stderr
    return r


def _runs(proj: Path) -> list[dict]:
    log = proj / "runs.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_caught_mutation_names_the_failing_test_and_assertion_and_restores_the_file(tmp_path: Path):
    proj = _project(tmp_path)
    mtime = (proj / "calc.py").stat().st_mtime_ns
    r = _run(tmp_path, _spec([_mutation()]), "--assertion-pattern", "AssertionError")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "test_calc.py::CalcTest::test_adds" in r.stdout
    assert "AssertionError: -1 != 5" in r.stdout
    assert "revert" in r.stdout
    assert "Ran 1 test" not in r.stdout
    assert (proj / "calc.py").read_text() == CALC
    assert (proj / "calc.py").stat().st_mtime_ns == mtime


def test_uncaught_mutation_exits_1_and_the_file_is_still_restored(tmp_path: Path):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(old="a - b", new="a + b", test="none")]))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "GREEN" in r.stdout
    assert (proj / "calc.py").read_text() == CALC


@pytest.mark.parametrize(
    "old,exit_code,run_count",
    [
        ("a * b", 2, 1),  # 0 matches: nothing written
        ("a + b", 0, 2),  # 1 match: applied, red, restored
        ("a", 2, 1),  # 2+ matches: nothing written
    ],
    ids=["zero-matches", "one-match", "two-matches"],
)
def test_old_string_must_match_exactly_once_and_nothing_is_written_otherwise(
    tmp_path: Path, old: str, exit_code: int, run_count: int
):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(old=old, new="a - b")]))
    assert r.returncode == exit_code, r.stdout + r.stderr
    if exit_code == 2:
        assert "matches" in r.stderr
    runs = _runs(proj)
    assert len(runs) == run_count
    assert sum(run["calc"] != CALC for run in runs) == run_count - 1
    assert (proj / "calc.py").read_text() == CALC


def test_a_crashing_test_command_exits_2_and_the_file_is_restored(tmp_path: Path):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(new="a + b  # CRASH")]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "crash" in r.stderr
    assert (proj / "calc.py").read_text() == CALC


def test_a_test_command_that_exceeds_its_timeout_exits_2_and_the_file_is_restored(tmp_path: Path):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(new="a + b  # HANG")], timeout=2))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "timed out" in r.stderr
    assert (proj / "calc.py").read_text() == CALC


def test_a_file_rewritten_mid_run_is_not_overwritten_by_the_restore(tmp_path: Path):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(new="a + b  # TAMPER")]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "changed while the tests ran" in r.stderr
    assert (proj / "calc.py").read_text() == "# rewritten by someone else\n"


def test_failing_clean_baseline_exits_2_without_mutating(tmp_path: Path):
    proj = _project(tmp_path)
    (proj / "calc.py").write_text(CALC.replace("a + b", "a * b"))
    before = (proj / "calc.py").read_text()
    r = _run(tmp_path, _spec([_mutation(old="a * b", new="a - b")]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "baseline" in r.stderr
    assert len(_runs(proj)) == 1
    assert (proj / "calc.py").read_text() == before


def test_baseline_copy_lives_under_tmpdir_during_each_run_and_is_removed_after(tmp_path: Path):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation("M1"), _mutation("M2", old="a - b", new="a + b", test="none")]))
    assert r.returncode == 1, r.stdout + r.stderr
    clean, first, second = _runs(proj)
    assert clean["tmpdir"] == {}
    for run in (first, second):
        assert len(run["tmpdir"]) == 1, run["tmpdir"]
        (files,) = run["tmpdir"].values()
        assert list(files.values()) == [CALC]
    assert r.stderr.count("scratch removed") == 2
    assert list((tmp_path / "tmp").iterdir()) == []


def test_spec_from_stdin_produces_the_same_transcript_as_the_same_spec_from_a_path(tmp_path: Path):
    _project(tmp_path)
    spec = _spec([_mutation()])
    from_path = _run(tmp_path, spec, "--assertion-pattern", "AssertionError")
    from_stdin = _run(tmp_path, spec, "--assertion-pattern", "AssertionError", stdin=json.dumps(spec), spec_arg="-")
    assert from_path.returncode == from_stdin.returncode == 0
    assert from_path.stdout == from_stdin.stdout
    assert "AssertionError" in from_stdin.stdout
