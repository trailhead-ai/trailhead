"""Tests for suite_queue.py, the host-wide queue that runs one full suite at a
time and lets a caller wait on the result in bounded slices.

Commands under test are real subprocesses that write their own start and end
marks, so serialisation is observed from the command's side. Every test points
CRAFT_SUITE_QUEUE_DIR at its own tmp_path, never the real cache dir.
"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
SCRIPT = REPO_ROOT / "plugins" / "craft" / "scripts" / "suite_queue.py"

MARK = (
    "import sys, time\n"
    "path, nap = sys.argv[1], float(sys.argv[2])\n"
    "open(path, 'a').write('start %r\\n' % time.time())\n"
    "time.sleep(nap)\n"
    "open(path, 'a').write('end %r\\n' % time.time())\n"
)


COMMIT_MID = (
    "import subprocess; subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@e.com', "
    "'-c', 'commit.gpgsign=false', 'commit', '-q', '--allow-empty', '-m', 'mid'], check=True)"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("suite_queue", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path):
    e = {k: v for k, v in os.environ.items() if not k.startswith("CRAFT_SUITE_QUEUE")}
    e["CRAFT_SUITE_QUEUE_DIR"] = str(tmp_path / "lock")
    e["HOME"] = str(tmp_path / "home")
    e.pop("XDG_CACHE_HOME", None)
    return e


def _job(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    return d


def _start_run(job: Path, command: list[str], env: dict, *extra: str, cwd=None) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(SCRIPT), "run", "--job", str(job), *extra, "--", *command],
        env=env,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _run(job: Path, command: list[str], env: dict, *extra: str, cwd=None) -> subprocess.CompletedProcess:
    p = _start_run(job, command, env, *extra, cwd=cwd)
    out, _ = p.communicate(timeout=60)
    return subprocess.CompletedProcess(p.args, p.returncode, out, "")


def _wait(job: Path, timeout: float, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "wait", "--job", str(job), "--timeout", str(timeout)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _marker(marks: Path, nap: float) -> list[str]:
    return [sys.executable, "-c", MARK, str(marks), str(nap)]


def _until(predicate, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _times(marks: Path) -> dict[str, float]:
    return {line.split()[0]: float(line.split()[1]) for line in marks.read_text().splitlines()}


def _alive(pid: int) -> bool:
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    state = r.stdout.strip()
    return bool(state) and not state.startswith("Z")


def _reap(pid_file: Path) -> None:
    if pid_file.exists():
        try:
            os.kill(int(pid_file.read_text()), signal.SIGKILL)
        except (ProcessLookupError, ValueError):
            pass


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    (r / "a.txt").write_text("a\n")
    _git(r, "add", "a.txt")
    _git(r, "commit", "-q", "-m", "init")
    return r


def test_second_run_starts_after_first_run_ends(tmp_path, env):
    marks1, marks2 = tmp_path / "m1", tmp_path / "m2"
    p1 = _start_run(_job(tmp_path, "j1"), _marker(marks1, 0.8), env)
    assert _until(marks1.exists)
    p2 = _start_run(_job(tmp_path, "j2"), _marker(marks2, 0.2), env)
    assert p1.wait(timeout=60) == 0 and p2.wait(timeout=60) == 0
    assert _times(marks2)["start"] >= _times(marks1)["end"]


@pytest.mark.parametrize("code", [0, 3])
def test_command_exit_code_passes_through_run_and_wait(tmp_path, env, code):
    job = _job(tmp_path, "j")
    r = _run(job, [sys.executable, "-c", f"raise SystemExit({code})"], env)
    assert r.returncode == code
    w = _wait(job, 5, env)
    assert w.returncode == code
    assert w.stdout.startswith(f"done {code} head=")


@pytest.mark.parametrize("dirty, expected_clean", [(False, "true"), (True, "false")])
def test_wait_reports_head_and_cleanliness_of_the_repo_the_suite_ran_in(tmp_path, env, repo, dirty, expected_clean):
    if dirty:
        (repo / "a.txt").write_text("changed\n")
    job = _job(tmp_path, "j")
    _run(job, [sys.executable, "-c", "pass"], env, cwd=repo)
    w = _wait(job, 5, env)
    assert w.stdout.strip() == f"done 0 head={_git(repo, 'rev-parse', 'HEAD')} clean={expected_clean}"


def test_commit_made_mid_run_shows_as_different_start_and_end_head(tmp_path, env, repo):
    job = _job(tmp_path, "j")
    start = _git(repo, "rev-parse", "HEAD")
    commit = COMMIT_MID
    _run(job, [sys.executable, "-c", commit], env, cwd=repo)
    rec = json.loads((job / "exit").read_text())
    assert rec["head"] == start
    assert rec["end_head"] == _git(repo, "rev-parse", "HEAD") != start


def test_commit_made_mid_run_is_not_reported_clean(tmp_path, env, repo):
    job = _job(tmp_path, "j")
    commit = COMMIT_MID
    _run(job, [sys.executable, "-c", commit], env, cwd=repo)
    assert _wait(job, 5, env).stdout.strip().endswith("clean=false")


def test_run_on_a_job_dir_holding_an_exit_file_refuses_and_does_not_run(tmp_path, env):
    job = _job(tmp_path, "j")
    (job / "exit").write_text("{}")
    marks = tmp_path / "m"
    r = _run(job, _marker(marks, 0), env)
    assert r.returncode == 2
    assert r.stdout.splitlines()[0] == "reason-code: job-dir-used"
    assert not marks.exists()


def test_wait_reports_done_when_the_run_finishes_inside_the_timeout(tmp_path, env):
    job = _job(tmp_path, "j")
    p = _start_run(job, _marker(tmp_path / "m", 0.5), env)
    w = _wait(job, 20, env)
    p.wait(timeout=60)
    assert (w.returncode, w.stdout.split()[:2]) == (0, ["done", "0"])


def test_wait_reports_running_after_waiting_the_full_timeout(tmp_path, env):
    job = _job(tmp_path, "j")
    marks = tmp_path / "m"
    p = _start_run(job, _marker(marks, 4), env)
    assert _until(marks.exists)
    t0 = time.monotonic()
    w = _wait(job, 1, env)
    elapsed = time.monotonic() - t0
    p.wait(timeout=60)
    assert (w.returncode, w.stdout.strip()) == (75, "running for 0m")
    assert elapsed >= 1


def test_wait_reports_the_live_holder_when_the_job_is_still_queued(tmp_path, env):
    holder, queued = _job(tmp_path, "holder"), _job(tmp_path, "queued")
    marks = tmp_path / "m"
    p1 = _start_run(holder, _marker(marks, 4), env)
    assert _until(marks.exists)
    p2 = _start_run(queued, _marker(tmp_path / "m2", 0), env)
    assert _until(lambda: (queued / "queued-at").exists())
    w = _wait(queued, 1, env)
    p1.wait(timeout=60)
    p2.wait(timeout=60)
    assert (w.returncode, w.stdout.strip()) == (75, f"queued behind {holder} for 0m")


def test_wait_reports_lost_when_the_holder_is_killed_and_the_next_run_starts(tmp_path, env):
    holder, queued = _job(tmp_path, "holder"), _job(tmp_path, "queued")
    pidfile, marks2 = tmp_path / "cmd.pid", tmp_path / "m2"
    hang = [
        sys.executable,
        "-c",
        "import os,sys,time;open(sys.argv[1],'w').write(str(os.getpid()));time.sleep(30)",
        str(pidfile),
    ]
    p1 = _start_run(holder, hang, env)
    try:
        assert _until(pidfile.exists)
        p2 = _start_run(queued, _marker(marks2, 0), env)
        assert _until(lambda: (queued / "queued-at").exists())
        p1.send_signal(signal.SIGKILL)
        p1.wait(timeout=60)
        w = _wait(holder, 2, env)
        assert (w.returncode, w.stdout.strip()) == (76, "lost")
        assert _until(marks2.exists)
        assert p2.wait(timeout=60) == 0
    finally:
        _reap(pidfile)


def test_a_command_outliving_the_hold_bound_is_killed_with_its_grandchild(tmp_path, env):
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "grand.pid"
    spawn = (
        "import subprocess,sys,time;"
        "g=subprocess.Popen(['sleep','30']);open(sys.argv[1],'w').write(str(g.pid));time.sleep(30)"
    )
    try:
        r = _run(job, [sys.executable, "-c", spawn, str(pidfile)], env, "--max-seconds", "1")
        rec = json.loads((job / "exit").read_text())
        assert (r.returncode, rec["code"], rec["timed_out"]) == (124, 124, True)
        assert _until(lambda: not _alive(int(pidfile.read_text())), timeout=5)
    finally:
        _reap(pidfile)


def test_run_queued_behind_a_timed_out_command_starts_once_it_is_killed(tmp_path, env):
    hung, nxt = _job(tmp_path, "hung"), _job(tmp_path, "next")
    started, marks = tmp_path / "started", tmp_path / "m"
    p1 = _start_run(
        hung,
        [sys.executable, "-c", "import sys,time;open(sys.argv[1],'w');time.sleep(30)", str(started)],
        env,
        "--max-seconds",
        "1",
    )
    assert _until(started.exists)
    p2 = _start_run(nxt, _marker(marks, 0), env)
    assert p1.wait(timeout=60) == 124
    assert p2.wait(timeout=60) == 0
    assert _times(marks)["start"] - started.stat().st_mtime < 10


def test_runs_overlap_when_the_queue_is_switched_off(tmp_path, env):
    env = {**env, "CRAFT_SUITE_QUEUE": "off"}
    marks1, marks2 = tmp_path / "m1", tmp_path / "m2"
    p1 = _start_run(_job(tmp_path, "j1"), _marker(marks1, 1.0), env)
    assert _until(marks1.exists)
    p2 = _start_run(_job(tmp_path, "j2"), _marker(marks2, 0), env)
    assert p2.wait(timeout=60) == 0
    p1.wait(timeout=60)
    assert _times(marks2)["start"] < _times(marks1)["end"]


def test_switched_off_run_prints_the_notice_and_still_writes_the_job_files(tmp_path, env):
    env = {**env, "CRAFT_SUITE_QUEUE": "off"}
    job = _job(tmp_path, "j")
    r = _run(job, [sys.executable, "-c", "print('hi')"], env)
    assert "queue: off" in r.stdout.splitlines()
    assert json.loads((job / "exit").read_text())["code"] == 0
    assert (job / "output.log").read_text() == "hi\n"
    assert _wait(job, 5, env).stdout.splitlines()[0] == "queue: off"


def test_runs_with_different_lock_dirs_do_not_block_each_other(tmp_path, env):
    marks1, marks2 = tmp_path / "m1", tmp_path / "m2"
    p1 = _start_run(_job(tmp_path, "j1"), _marker(marks1, 1.0), env)
    assert _until(marks1.exists)
    other = {**env, "CRAFT_SUITE_QUEUE_DIR": str(tmp_path / "lock2")}
    p2 = _start_run(_job(tmp_path, "j2"), _marker(marks2, 0), other)
    assert p2.wait(timeout=60) == 0
    p1.wait(timeout=60)
    assert _times(marks2)["start"] < _times(marks1)["end"]


def test_a_detached_grandchild_does_not_keep_the_lock_after_the_command_exits(tmp_path, env):
    pidfile = tmp_path / "sleeper.pid"
    leave = (
        "import subprocess,sys;"
        "g=subprocess.Popen(['sleep','30'],close_fds=False,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);"
        "open(sys.argv[1],'w').write(str(g.pid))"
    )
    try:
        assert _run(_job(tmp_path, "j1"), [sys.executable, "-c", leave, str(pidfile)], env).returncode == 0
        t0 = time.monotonic()
        assert _run(_job(tmp_path, "j2"), [sys.executable, "-c", "pass"], env).returncode == 0
        assert time.monotonic() - t0 < 10
    finally:
        _reap(pidfile)


@pytest.mark.parametrize("via", ["xdg", "home"])
def test_default_lock_dir_follows_xdg_cache_home_then_home(tmp_path, env, via):
    env = {k: v for k, v in env.items() if k != "CRAFT_SUITE_QUEUE_DIR"}
    if via == "xdg":
        env["XDG_CACHE_HOME"] = str(tmp_path / "xdg")
        base = tmp_path / "xdg" / "craft"
    else:
        base = tmp_path / "home" / ".cache" / "craft"
    assert _run(_job(tmp_path, "j"), [sys.executable, "-c", "pass"], env).returncode == 0
    assert any(p.name.startswith("suite-queue") for p in base.iterdir())
    assert stat.S_IMODE(base.stat().st_mode) == 0o700


def test_an_existing_lock_dir_keeps_its_mode(tmp_path, env):
    lock = tmp_path / "lock"
    lock.mkdir(mode=0o755)
    lock.chmod(0o755)
    assert _run(_job(tmp_path, "j"), [sys.executable, "-c", "pass"], env).returncode == 0
    assert stat.S_IMODE(lock.stat().st_mode) == 0o755


def test_output_log_and_exit_file_are_private(tmp_path, env):
    job = _job(tmp_path, "j")
    _run(job, [sys.executable, "-c", "print('x')"], env)
    modes = {n: stat.S_IMODE((job / n).stat().st_mode) for n in ("output.log", "exit")}
    assert modes == {"output.log": 0o600, "exit": 0o600}


def test_output_log_holds_stdout_and_stderr_of_the_command(tmp_path, env):
    job = _job(tmp_path, "j")
    _run(job, [sys.executable, "-c", "import sys;print('out');print('err',file=sys.stderr)"], env)
    assert sorted((job / "output.log").read_text().split()) == ["err", "out"]


def _case_job_dir_missing(tmp_path, env):
    return ["run", "--job", str(tmp_path / "nope"), "--", "true"], env


def _case_job_dir_used(tmp_path, env):
    job = _job(tmp_path, "j")
    (job / "stray").write_text("x")
    return ["run", "--job", str(job), "--", "true"], env


def _case_no_command(tmp_path, env):
    return ["run", "--job", str(_job(tmp_path, "j"))], env


def _case_no_command_after_separator(tmp_path, env):
    return ["run", "--job", str(_job(tmp_path, "j")), "--"], env


def _case_invalid_max_seconds(tmp_path, env):
    return ["run", "--job", str(_job(tmp_path, "j")), "--max-seconds", "abc", "--", "true"], env


def _case_zero_max_seconds(tmp_path, env):
    return ["run", "--job", str(_job(tmp_path, "j")), "--max-seconds", "0", "--", "true"], env


def _case_invalid_wait_timeout(tmp_path, env):
    return ["wait", "--job", str(_job(tmp_path, "j")), "--timeout", "-1"], env


def _case_wait_job_dir_missing(tmp_path, env):
    return ["wait", "--job", str(tmp_path / "nope"), "--timeout", "1"], env


def _case_lock_dir_unwritable(tmp_path, env):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a dir")
    return ["run", "--job", str(_job(tmp_path, "j")), "--", "true"], {
        **env,
        "CRAFT_SUITE_QUEUE_DIR": str(blocker / "sub"),
    }


def _case_unopenable_lock_file(tmp_path, env):
    lock = tmp_path / "lock"
    lock.mkdir(mode=0o700)
    (lock / "suite-queue.lock").touch(mode=0o000)
    return ["run", "--job", str(_job(tmp_path, "j")), "--", "true"], env


def _case_symlinked_lock_file(tmp_path, env):
    lock = tmp_path / "lock"
    lock.mkdir(mode=0o700)
    target = tmp_path / "elsewhere"
    target.write_text("")
    (lock / "suite-queue.lock").symlink_to(target)
    return ["run", "--job", str(_job(tmp_path, "j")), "--", "true"], env


REFUSALS = [
    (_case_job_dir_missing, "job-dir-missing"),
    (_case_job_dir_used, "job-dir-used"),
    (_case_no_command, "no-command"),
    (_case_no_command_after_separator, "no-command"),
    (_case_invalid_max_seconds, "invalid-timeout"),
    (_case_zero_max_seconds, "invalid-timeout"),
    (_case_invalid_wait_timeout, "invalid-timeout"),
    (_case_wait_job_dir_missing, "job-dir-missing"),
    (_case_lock_dir_unwritable, "lock-dir-unwritable"),
    (_case_unopenable_lock_file, "lock-dir-unwritable"),
    (_case_symlinked_lock_file, "lock-dir-untrusted"),
]


@pytest.mark.parametrize("build, code", REFUSALS, ids=[b.__name__ for b, _ in REFUSALS])
def test_refusal_exits_2_with_its_reason_code_and_a_plain_sentence(tmp_path, env, build, code):
    argv, e = build(tmp_path, env)
    r = subprocess.run([sys.executable, str(SCRIPT), *argv], env=e, capture_output=True, text=True, timeout=60)
    lines = r.stderr.splitlines()
    assert r.returncode == 2
    assert lines[0] == f"reason-code: {code}"
    assert len(lines) == 2 and lines[1].endswith(".")


def test_lock_dir_owned_by_another_user_is_refused_and_the_command_does_not_run(tmp_path, env, monkeypatch, capsys):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    (tmp_path / "lock").mkdir(mode=0o700)
    job = _job(tmp_path, "j")
    marks = tmp_path / "m"
    mod = _load_module()
    rc = mod.main(["run", "--job", str(job), "--", *_marker(marks, 0)], getuid=lambda: os.getuid() + 1)
    assert rc == 2
    assert capsys.readouterr().err.splitlines()[0] == "reason-code: lock-dir-untrusted"
    assert not marks.exists()
