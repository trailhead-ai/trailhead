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
import re
import signal
import subprocess
import sys
import time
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
import subprocess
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
if "DELETE" in calc:
    Path("calc.py").unlink()
if "BLOCK" in calc:
    Path("running").write_text(str(os.getpid()))
    deadline = time.time() + 60
    while not Path("release").exists() and time.time() < deadline:
        time.sleep(0.05)
if "DOUBLESIGNAL" in calc:
    os.kill(os.getppid(), signal.SIGTERM)
    os.kill(os.getppid(), signal.SIGINT)
    time.sleep(60)
if "ESCAPE" in calc:
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], start_new_session=True)
    time.sleep(60)
if "LOCKSCRATCH" in calc:
    for d in tmpdir.iterdir():
        os.chmod(d, 0o500)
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


def _kept_baseline(stderr: str) -> Path:
    m = re.search(r"baseline kept at (\S+)", stderr)
    assert m, stderr
    return Path(m.group(1))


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
    assert "M1 [revert] expected test: test_calc.py::CalcTest::test_adds (seen in failing output: yes)" in r.stdout
    assert "failing assertion" in r.stdout
    assert "Ran 1 test" not in r.stdout
    assert (proj / "calc.py").read_text() == CALC
    assert (proj / "calc.py").stat().st_mtime_ns == mtime


def test_a_red_run_that_never_names_the_expected_test_says_so_in_the_entry_header(tmp_path: Path):
    _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(test="test_calc.py::CalcTest::test_subtracts")]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "expected test: test_calc.py::CalcTest::test_subtracts (seen in failing output: no)" in r.stdout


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
    assert _kept_baseline(r.stderr).read_bytes() == CALC.encode()


def test_a_test_command_that_deletes_the_target_exits_2_and_keeps_a_recoverable_baseline(tmp_path: Path):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(new="a + b  # DELETE")]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Traceback" not in r.stderr
    kept = _kept_baseline(r.stderr)
    assert kept.read_bytes() == CALC.encode()
    assert f"cp {kept} " in r.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_a_target_that_cannot_be_written_exits_2_and_names_the_baseline(tmp_path: Path):
    proj = _project(tmp_path)
    (proj / "calc.py").chmod(0o444)
    r = _run(tmp_path, _spec([_mutation()]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Traceback" not in r.stderr
    assert "restore failed" in r.stderr
    assert _kept_baseline(r.stderr).read_bytes() == CALC.encode()
    assert (proj / "calc.py").read_text() == CALC


def test_sigterm_during_a_run_restores_the_file_and_exits_neither_0_nor_1(tmp_path: Path):
    proj = _project(tmp_path)
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_spec([_mutation(new="a + b  # BLOCK")])))
    p = subprocess.Popen(
        [sys.executable, str(HELPER), str(spec_path)],
        cwd=proj,
        env={**os.environ, "TMPDIR": str(tmp_path / "tmp")},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.time() + 30
        while not (proj / "running").exists():
            assert p.poll() is None, p.communicate()
            assert time.time() < deadline, "the test command never started"
            time.sleep(0.02)
        assert (proj / "calc.py").read_text() != CALC
        p.send_signal(signal.SIGTERM)
        _, err = p.communicate(timeout=30)
    finally:
        (proj / "release").write_text("")
        if p.poll() is None:
            p.kill()
    assert p.returncode not in (0, 1), err
    assert "Traceback" not in err
    assert (proj / "calc.py").read_text() == CALC
    with pytest.raises(ProcessLookupError):
        os.kill(int((proj / "running").read_text()), 0)


def test_a_second_signal_right_behind_the_first_still_restores_the_file_and_leaves_no_baseline_behind(tmp_path: Path):
    proj = _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation(new="a + b  # DOUBLESIGNAL")]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Traceback" not in r.stderr
    assert "baseline kept" not in r.stderr
    assert (proj / "calc.py").read_text() == CALC


def test_a_grandchild_holding_the_output_pipe_cannot_hang_the_helper_after_a_timeout(tmp_path: Path):
    proj = _project(tmp_path)
    started = time.monotonic()
    r = _run(tmp_path, _spec([_mutation(new="a + b  # ESCAPE")], timeout=2))
    assert time.monotonic() - started < 15
    assert r.returncode == 2, r.stdout + r.stderr
    assert "timed out" in r.stderr
    assert (proj / "calc.py").read_text() == CALC


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_an_unreadable_target_exits_2_without_a_traceback(tmp_path: Path):
    proj = _project(tmp_path)
    spec = _spec([_mutation()])
    spec["test_command"] = [sys.executable, "-c", "pass"]
    (proj / "calc.py").chmod(0o000)
    try:
        r = _run(tmp_path, spec)
    finally:
        (proj / "calc.py").chmod(0o644)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Traceback" not in r.stderr
    assert "PermissionError" in r.stderr
    assert (proj / "calc.py").read_text() == CALC


def test_a_symlinked_target_is_refused_and_nothing_is_written_through_it(tmp_path: Path):
    proj = _project(tmp_path)
    (proj / "real_calc.py").write_text(CALC)
    (proj / "calc.py").unlink()
    (proj / "calc.py").symlink_to("real_calc.py")
    r = _run(tmp_path, _spec([_mutation()]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "symlink" in r.stderr
    assert _runs(proj) == []
    assert (proj / "real_calc.py").read_text() == CALC


@pytest.mark.parametrize(
    "field,value,extra",
    [
        ("file", 5, ()),
        ("file", "calc.py", ("--assertion-pattern", "(")),
        ("timeout", True, ()),
        ("timeout", float("inf"), ()),
        ("timeout", float("nan"), ()),
    ],
    ids=[
        "file-is-not-a-string",
        "assertion-pattern-is-not-a-regex",
        "timeout-is-a-bool",
        "timeout-is-infinite",
        "timeout-is-not-a-number",
    ],
)
def test_malformed_input_exits_2_before_any_run_and_leaves_the_file_alone(
    tmp_path: Path, field: str, value: object, extra: tuple
):
    proj = _project(tmp_path)
    spec = _spec([_mutation()])
    spec[field] = value
    r = _run(tmp_path, spec, *extra)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Traceback" not in r.stderr
    assert "unexpected" not in r.stderr
    assert _runs(proj) == []
    assert (proj / "calc.py").read_text() == CALC


def test_a_pattern_that_matches_nothing_labels_the_fallback_as_an_output_tail(tmp_path: Path):
    _project(tmp_path)
    r = _run(tmp_path, _spec([_mutation()]), "--assertion-pattern", "NO-LINE-HAS-THIS")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "output tail" in r.stdout
    assert "failing assertion" not in r.stdout
    assert "AssertionError: -1 != 5" in r.stdout


def test_failing_clean_baseline_exits_2_without_mutating(tmp_path: Path):
    proj = _project(tmp_path)
    (proj / "calc.py").write_text(CALC.replace("a + b", "a * b"))
    before = (proj / "calc.py").read_text()
    r = _run(tmp_path, _spec([_mutation(old="a * b", new="a - b")]))
    assert r.returncode == 2, r.stdout + r.stderr
    assert "baseline" in r.stderr
    assert len(_runs(proj)) == 1
    assert (proj / "calc.py").read_text() == before


def test_baseline_copy_lives_under_tmpdir_during_each_run_and_only_the_current_one_is_there(tmp_path: Path):
    proj = _project(tmp_path)
    mutations = [_mutation("M1"), _mutation("M2", old="a - b", new="a + b", test="none"), _mutation("M3")]
    r = _run(tmp_path, _spec(mutations))
    assert r.returncode == 1, r.stdout + r.stderr
    clean, *mutated = _runs(proj)
    assert clean["tmpdir"] == {}
    assert len(mutated) == 3
    for run in mutated:
        assert len(run["tmpdir"]) == 1, run["tmpdir"]
        (files,) = run["tmpdir"].values()
        assert list(files.values()) == [CALC]
    scratches = [next(iter(run["tmpdir"])) for run in mutated]
    assert len(set(scratches)) == 3
    assert f"scratch removed {tmp_path / 'tmp' / scratches[-1]}" in r.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_a_scratch_directory_that_cannot_be_removed_is_reported_not_claimed_removed(tmp_path: Path):
    proj = _project(tmp_path)
    try:
        r = _run(tmp_path, _spec([_mutation(new="a - b  # LOCKSCRATCH")]))
    finally:
        for d in (tmp_path / "tmp").iterdir():
            d.chmod(0o700)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "could not remove scratch" in r.stderr
    assert "scratch removed" not in r.stderr
    assert (proj / "calc.py").read_text() == CALC


def test_spec_from_stdin_produces_the_same_transcript_as_the_same_spec_from_a_path(tmp_path: Path):
    _project(tmp_path)
    spec = _spec([_mutation()])
    from_path = _run(tmp_path, spec, "--assertion-pattern", "AssertionError")
    from_stdin = _run(tmp_path, spec, "--assertion-pattern", "AssertionError", stdin=json.dumps(spec), spec_arg="-")
    assert from_path.returncode == from_stdin.returncode == 0
    assert from_path.stdout == from_stdin.stdout
    assert "AssertionError" in from_stdin.stdout
