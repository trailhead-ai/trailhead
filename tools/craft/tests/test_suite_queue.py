"""Tests for suite_queue.py, the host-wide queue that runs one full suite at a
time and lets a caller wait on the result in bounded slices.

Commands under test are real subprocesses that write their own start and end
marks, so serialisation is observed from the command's side. Every test points
CRAFT_SUITE_QUEUE_DIR at its own tmp_path, never the real cache dir.
"""

from __future__ import annotations

import fcntl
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


GREEN_EXIT = json.dumps({"code": 0, "head": None, "clean": True, "end_head": None, "end_clean": True})


def _other_user_after(calls: int):
    seen = []

    def getuid() -> int:
        seen.append(1)
        return os.getuid() if len(seen) <= calls else os.getuid() + 1

    return getuid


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


def test_the_exit_record_names_the_command_the_run_executed(tmp_path, env):
    job = _job(tmp_path, "j")
    command = [sys.executable, "-c", "print('ran')"]

    _run(job, command, env)

    assert json.loads((job / "exit").read_text())["command"] == command


def test_a_finished_runs_record_is_readable_by_a_caller_and_a_job_that_never_ran_has_none(tmp_path, env):
    ran, never = _job(tmp_path, "ran"), _job(tmp_path, "never")
    command = [sys.executable, "-c", "pass"]
    _run(ran, command, env)
    queue = _load_module()

    assert queue.trusted_record(ran)["command"] == command
    assert queue.trusted_record(never) is None


def test_a_record_is_not_trusted_while_the_run_that_would_write_it_is_alive(tmp_path):
    job = _dead_run_with_exit(tmp_path, GREEN_EXIT)
    queue = _load_module()
    holder = os.open(job / "alive", os.O_RDWR)
    fcntl.flock(holder, fcntl.LOCK_EX)
    try:
        alive = queue.trusted_record(job)
    finally:
        os.close(holder)

    assert alive is None
    assert queue.trusted_record(job)["code"] == 0


def test_commit_made_mid_run_shows_as_different_start_and_end_head(tmp_path, env, repo):
    job = _job(tmp_path, "j")
    start = _git(repo, "rev-parse", "HEAD")
    _run(job, [sys.executable, "-c", COMMIT_MID], env, cwd=repo)
    rec = json.loads((job / "exit").read_text())
    assert rec["head"] == start
    assert rec["end_head"] == _git(repo, "rev-parse", "HEAD") != start


def test_commit_made_mid_run_is_not_reported_clean(tmp_path, env, repo):
    job = _job(tmp_path, "j")
    _run(job, [sys.executable, "-c", COMMIT_MID], env, cwd=repo)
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


def _hang(pidfile: Path, extra: str = "") -> list[str]:
    return [
        sys.executable,
        "-c",
        f"import os,sys,time,signal;{extra}open(sys.argv[1],'w').write(str(os.getpid()));time.sleep(30)",
        str(pidfile),
    ]


def test_wait_reports_lost_when_run_is_killed_even_if_a_live_pid_is_on_file(tmp_path, env):
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "cmd.pid"
    p = _start_run(job, _hang(pidfile), env)
    try:
        assert _until(pidfile.exists)
        p.send_signal(signal.SIGKILL)
        p.wait(timeout=60)
        (job / "pid").write_text(str(os.getpid()))
        w = _wait(job, 2, env)
        assert (w.returncode, w.stdout.strip()) == (76, "lost")
    finally:
        _reap(pidfile)


PROBE = (
    "import os, sys\n"
    "pid = int(open(sys.argv[1]).read())\n"
    "try:\n"
    "    os.kill(pid, 0)\n"
    "    state = 'alive'\n"
    "    try:\n"
    "        stat = open('/proc/%d/stat' % pid).read()\n"
    "    except OSError:\n"
    "        stat = None\n"
    "    if stat is not None and stat.rsplit(')', 1)[1].split()[0] == 'Z':\n"
    "        state = 'gone'\n"
    "except ProcessLookupError:\n"
    "    state = 'gone'\n"
    "open(sys.argv[2], 'w').write(state)\n"
)

SIGNALS = [
    pytest.param(
        signal.SIGKILL,
        marks=pytest.mark.skipif(not sys.platform.startswith("linux"), reason="parent-death signal is Linux only"),
    ),
    signal.SIGTERM,
    signal.SIGHUP,
    signal.SIGINT,
]


@pytest.mark.parametrize("sig", SIGNALS)
def test_the_suite_is_gone_before_the_queued_run_starts_when_run_is_signalled(tmp_path, env, sig):
    holder, queued = _job(tmp_path, "holder"), _job(tmp_path, "queued")
    pidfile, verdict = tmp_path / "cmd.pid", tmp_path / "verdict"
    p1 = _start_run(holder, _hang(pidfile), env)
    try:
        assert _until(pidfile.exists)
        p2 = _start_run(queued, [sys.executable, "-c", PROBE, str(pidfile), str(verdict)], env)
        assert _until(lambda: (queued / "queued-at").exists())
        p1.send_signal(sig)
        p1.wait(timeout=60)
        assert p2.wait(timeout=60) == 0
        assert verdict.read_text() == "gone"
    finally:
        _reap(pidfile)


def test_a_signalled_run_records_the_signal_as_its_exit_and_prints_it(tmp_path, env):
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "cmd.pid"
    p = _start_run(job, _hang(pidfile), env)
    try:
        assert _until(pidfile.exists)
        p.send_signal(signal.SIGTERM)
        out, _ = p.communicate(timeout=60)
        w = _wait(job, 2, env)
        assert (p.returncode, w.returncode) == (143, 143)
        assert out.strip() == w.stdout.strip() and out.startswith("done 143 head=")
    finally:
        _reap(pidfile)


def test_a_suite_that_signals_itself_dies_of_that_signal_without_waiting(tmp_path, env):
    job = _job(tmp_path, "j")
    selfterm = "import os,signal,time; os.kill(os.getpid(), signal.SIGTERM); time.sleep(5)"
    t0 = time.monotonic()
    r = _run(job, [sys.executable, "-c", selfterm], env)
    assert (r.returncode, time.monotonic() - t0 < 4) == (143, True)


@pytest.mark.needs_process_table
def test_a_second_term_during_shutdown_still_ends_with_the_suite_gone_and_an_exit_record(tmp_path, env):
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "cmd.pid"
    got_term = tmp_path / "got-term"
    note = f"signal.signal(signal.SIGTERM, lambda *a: open({str(got_term)!r}, 'w').close());"
    p = _start_run(job, _hang(pidfile, note), env)
    try:
        assert _until(pidfile.exists)
        p.send_signal(signal.SIGTERM)
        assert _until(got_term.exists)
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=10)
        assert (job / "exit").exists()
        assert _until(lambda: not _alive(int(pidfile.read_text())), timeout=5)
    finally:
        _reap(pidfile)


def test_the_term_handler_ignores_further_signals_before_it_raises(env):
    mod = _load_module()
    saved = {s: signal.getsignal(s) for s in mod.CATCH}
    try:
        with pytest.raises(mod._Signalled):
            mod._raise_signalled(signal.SIGTERM, None)
        assert {s: signal.getsignal(s) for s in mod.CATCH} == {s: signal.SIG_IGN for s in mod.CATCH}
    finally:
        for s, h in saved.items():
            signal.signal(s, h)


def test_a_run_that_finishes_between_the_exit_check_and_the_liveness_check_is_done_not_lost(tmp_path, monkeypatch):
    mod = _load_module()
    job = _job(tmp_path, "j")

    def finishes_as_the_lock_is_dropped(_job, _getuid):
        (job / "exit").write_text(
            json.dumps({"code": 0, "head": None, "clean": False, "end_head": None, "end_clean": False})
        )
        return True

    monkeypatch.setattr(mod, "_run_is_dead", finishes_as_the_lock_is_dropped)
    assert mod._state(job) == ("done 0 head=none clean=false", 0)


@pytest.mark.needs_process_table
def test_a_suite_ignoring_term_is_killed_once_the_grace_has_passed(tmp_path, env):
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "cmd.pid"
    p = _start_run(job, _hang(pidfile, "signal.signal(signal.SIGTERM, signal.SIG_IGN);"), env)
    try:
        assert _until(pidfile.exists)
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=10)
        assert _until(lambda: not _alive(int(pidfile.read_text())), timeout=5)
    finally:
        _reap(pidfile)


@pytest.mark.needs_process_table
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_signalled_run_kills_the_suites_whole_process_group(tmp_path, env, sig):
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "grand.pid"
    spawn = (
        "import subprocess,sys,time;"
        "g=subprocess.Popen(['sleep','30']);open(sys.argv[1],'w').write(str(g.pid));time.sleep(30)"
    )
    p = _start_run(job, [sys.executable, "-c", spawn, str(pidfile)], env)
    try:
        assert _until(pidfile.exists)
        p.send_signal(sig)
        p.wait(timeout=60)
        assert _until(lambda: not _alive(int(pidfile.read_text())), timeout=5)
    finally:
        _reap(pidfile)


def test_run_prints_the_suite_output_then_what_wait_prints_for_a_finished_red_job(tmp_path, env, repo):
    job = _job(tmp_path, "j")
    r = _run(job, [sys.executable, "-c", "print('FAILED x');raise SystemExit(3)"], env, cwd=repo)
    w = _wait(job, 5, env)
    assert r.returncode == w.returncode == 3
    assert w.stdout == f"done 3 head={_git(repo, 'rev-parse', 'HEAD')} clean=true\n"
    assert r.stdout == "FAILED x\n" + w.stdout


@pytest.mark.needs_process_table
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


def test_output_log_exit_and_liveness_files_are_private(tmp_path, env):
    job = _job(tmp_path, "j")
    _run(job, [sys.executable, "-c", "print('x')"], env)
    modes = {n: stat.S_IMODE((job / n).stat().st_mode) for n in ("output.log", "exit", "alive")}
    assert modes == {"output.log": 0o600, "exit": 0o600, "alive": 0o600}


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


def _case_symlinked_liveness_file(tmp_path, env):
    job = _job(tmp_path, "j")
    target = tmp_path / "elsewhere"
    target.write_text("")
    (job / "alive").symlink_to(target)
    return ["wait", "--job", str(job), "--timeout", "1"], env


def _case_group_writable_lock_dir(tmp_path, env):
    lock = tmp_path / "lock"
    lock.mkdir()
    lock.chmod(0o770)
    return ["run", "--job", str(_job(tmp_path, "j")), "--", "true"], env


def _case_world_writable_lock_dir(tmp_path, env):
    lock = tmp_path / "lock"
    lock.mkdir()
    lock.chmod(0o707)
    return ["run", "--job", str(_job(tmp_path, "j")), "--", "true"], env


def _case_non_regular_lock_file(tmp_path, env):
    lock = tmp_path / "lock"
    lock.mkdir(mode=0o700)
    os.mkfifo(lock / "suite-queue.lock")
    return ["run", "--job", str(_job(tmp_path, "j")), "--", "true"], env


def _dead_run_with_exit(tmp_path, record: str | None = None) -> Path:
    job = _job(tmp_path, "j")
    (job / "alive").touch(mode=0o600)
    if record is not None:
        (job / "exit").write_text(record)
    return job


def _case_symlinked_exit_file(tmp_path, env):
    job = _dead_run_with_exit(tmp_path)
    target = tmp_path / "elsewhere"
    target.write_text(GREEN_EXIT)
    (job / "exit").symlink_to(target)
    return ["wait", "--job", str(job), "--timeout", "1"], env


def _case_non_regular_exit_file(tmp_path, env):
    job = _dead_run_with_exit(tmp_path)
    os.mkfifo(job / "exit")
    return ["wait", "--job", str(job), "--timeout", "1"], env


def _case_non_regular_liveness_file(tmp_path, env):
    job = _job(tmp_path, "j")
    os.mkfifo(job / "alive")
    return ["wait", "--job", str(job), "--timeout", "1"], env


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
    (_case_symlinked_liveness_file, "job-dir-untrusted"),
    (_case_non_regular_liveness_file, "job-dir-untrusted"),
    (_case_group_writable_lock_dir, "lock-dir-untrusted"),
    (_case_world_writable_lock_dir, "lock-dir-untrusted"),
    (_case_non_regular_lock_file, "lock-dir-untrusted"),
    (_case_symlinked_exit_file, "job-dir-untrusted"),
    (_case_non_regular_exit_file, "job-dir-untrusted"),
]


@pytest.mark.parametrize("build, code", REFUSALS, ids=[b.__name__ for b, _ in REFUSALS])
def test_refusal_exits_2_with_its_reason_code_and_a_plain_sentence(tmp_path, env, build, code):
    argv, e = build(tmp_path, env)
    r = subprocess.run([sys.executable, str(SCRIPT), *argv], env=e, capture_output=True, text=True, timeout=60)
    lines = r.stderr.splitlines()
    assert r.returncode == 2
    assert lines[0] == f"reason-code: {code}"
    assert len(lines) == 2 and lines[1].endswith(".")


@pytest.mark.skipif(os.getuid() == 0, reason="the root-owned lock dir is only foreign to a non-root user")
def test_lock_dir_owned_by_another_user_is_refused_and_the_command_does_not_run(tmp_path, env, monkeypatch, capsys):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("CRAFT_SUITE_QUEUE_DIR", "/")
    job = _job(tmp_path, "j")
    marks = tmp_path / "m"
    mod = _load_module()
    rc = mod.main(["run", "--job", str(job), "--", *_marker(marks, 0)])
    assert rc == 2
    assert capsys.readouterr().err.splitlines()[0] == "reason-code: lock-dir-untrusted"
    assert not marks.exists()


def test_liveness_file_owned_by_another_user_is_refused_by_wait(tmp_path, env, monkeypatch, capsys):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    job = _job(tmp_path, "j")
    (job / "alive").touch(mode=0o600)
    rc = _load_module().main(["wait", "--job", str(job), "--timeout", "1"], getuid=lambda: os.getuid() + 1)
    assert rc == 2
    assert capsys.readouterr().err.splitlines()[0] == "reason-code: job-dir-untrusted"


def test_wait_ignores_an_exit_file_planted_while_the_run_is_live(tmp_path, env):
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "cmd.pid"
    p = _start_run(job, _hang(pidfile), env)
    try:
        assert _until(pidfile.exists)
        (job / "exit").write_text(GREEN_EXIT)
        w = _wait(job, 1, env)
        assert (w.returncode, w.stdout.strip()) == (75, "running for 0m")
    finally:
        p.send_signal(signal.SIGKILL)
        p.wait(timeout=60)
        _reap(pidfile)


def test_wait_ignores_an_exit_file_planted_in_a_queued_job(tmp_path, env):
    holder, queued = _job(tmp_path, "holder"), _job(tmp_path, "queued")
    marks = tmp_path / "m"
    p1 = _start_run(holder, _marker(marks, 4), env)
    assert _until(marks.exists)
    p2 = _start_run(queued, _marker(tmp_path / "m2", 0), env)
    assert _until(lambda: (queued / "queued-at").exists())
    (queued / "exit").write_text(GREEN_EXIT)
    w = _wait(queued, 1, env)
    p1.wait(timeout=60)
    p2.wait(timeout=60)
    assert (w.returncode, w.stdout.strip()) == (75, f"queued behind {holder} for 0m")


def test_exit_file_owned_by_another_user_is_refused_by_wait(tmp_path, env, monkeypatch, capsys):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    job = _dead_run_with_exit(tmp_path, GREEN_EXIT)
    rc = _load_module().main(["wait", "--job", str(job), "--timeout", "1"], getuid=_other_user_after(1))
    assert rc == 2
    assert capsys.readouterr().err.splitlines()[0] == "reason-code: job-dir-untrusted"


@pytest.mark.parametrize(
    "record",
    [
        "not json",
        "[]",
        json.dumps({"code": "0\nforged"}),
        json.dumps({"code": True}),
        json.dumps({"code": 0, "head": "abc123\nforged: done 0"}),
        json.dumps({"code": 0, "head": "abc123"}),
        json.dumps({"code": 0, "head": 7}),
        "[" * 60000,
    ],
    ids=[
        "not-json",
        "not-an-object",
        "code-with-newline",
        "code-bool",
        "head-with-newline",
        "head-too-short",
        "head-not-str",
        "deeply-nested",
    ],
)
def test_wait_reports_lost_for_a_malformed_exit_record(tmp_path, env, record):
    job = _dead_run_with_exit(tmp_path, record)
    w = _wait(job, 1, env)
    assert (w.returncode, w.stdout, w.stderr) == (76, "lost\n", "")


def test_wait_prints_a_forty_hex_head_from_a_well_formed_exit_record(tmp_path, env):
    head = "ab" * 20
    job = _dead_run_with_exit(
        tmp_path, json.dumps({"code": 3, "head": head, "clean": True, "end_head": head, "end_clean": True})
    )
    w = _wait(job, 1, env)
    assert (w.returncode, w.stdout.strip()) == (3, f"done 3 head={head} clean=true")


def test_a_queued_job_reports_its_holder_on_one_line_even_if_the_holder_path_holds_a_newline(tmp_path, env):
    holder, queued = _job(tmp_path, "ho\nlder"), _job(tmp_path, "queued")
    marks = tmp_path / "m"
    p1 = _start_run(holder, _marker(marks, 4), env)
    assert _until(marks.exists)
    p2 = _start_run(queued, _marker(tmp_path / "m2", 0), env)
    assert _until(lambda: (queued / "queued-at").exists())
    w = _wait(queued, 1, env)
    p1.wait(timeout=60)
    p2.wait(timeout=60)
    assert (w.returncode, w.stdout) == (75, f"queued behind {tmp_path}/ho?lder for 0m\n")


def test_a_lock_file_owned_by_another_user_is_refused_after_it_is_opened(tmp_path, env, monkeypatch, capsys):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    (tmp_path / "lock").mkdir(mode=0o700)
    marks = tmp_path / "m"
    rc = _load_module().main(
        ["run", "--job", str(_job(tmp_path, "j")), "--", *_marker(marks, 0)], getuid=_other_user_after(2)
    )
    assert rc == 2
    assert capsys.readouterr().err.splitlines()[0] == "reason-code: lock-dir-untrusted"
    assert not marks.exists()


def test_a_job_dir_owned_by_another_user_is_refused_and_the_command_does_not_run(tmp_path, env, monkeypatch, capsys):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    marks = tmp_path / "m"
    job = _job(tmp_path, "j")
    rc = _load_module().main(["run", "--job", str(job), "--", *_marker(marks, 0)], getuid=lambda: os.getuid() + 1)
    assert rc == 2
    assert capsys.readouterr().err.splitlines()[0] == "reason-code: job-dir-untrusted"
    assert not marks.exists()
    assert list(job.iterdir()) == []


def test_an_output_log_planted_as_a_symlink_after_the_empty_check_is_not_written_through(
    tmp_path, env, monkeypatch, capsys
):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    mod = _load_module()
    job = _job(tmp_path, "j")
    victim = tmp_path / "victim"
    victim.write_text("precious")
    marks = tmp_path / "m"
    real_git_state = mod._git_state

    def plant_then_read_git(*a, **kw):
        if not (job / "output.log").is_symlink():
            (job / "output.log").symlink_to(victim)
        return real_git_state(*a, **kw)

    monkeypatch.setattr(mod, "_git_state", plant_then_read_git)
    rc = mod.main(["run", "--job", str(job), "--", *_marker(marks, 0)])
    assert rc == 2
    assert capsys.readouterr().err.splitlines()[0] == "reason-code: job-dir-untrusted"
    assert victim.read_text() == "precious"
    assert not marks.exists()


def test_an_exit_tmp_planted_as_a_symlink_during_the_run_is_not_written_through(tmp_path, env):
    job = _job(tmp_path, "j")
    victim = tmp_path / "victim"
    victim.write_text("precious")
    plant = f"import os; os.symlink({str(victim)!r}, {str(job / '.exit.tmp')!r})"
    r = _run(job, [sys.executable, "-c", plant], env)
    assert r.returncode == 0
    assert victim.read_text() == "precious"
    w = _wait(job, 1, env)
    assert (w.returncode, w.stdout.split()[:2]) == (0, ["done", "0"])


@pytest.mark.parametrize("error", [ProcessLookupError, PermissionError])
def test_signalling_a_group_with_nothing_left_to_kill_is_not_an_error(error):
    # Linux answers ESRCH for a group that is gone; macOS answers EPERM for one whose only members are zombies.
    def killpg(pgid, signum):
        raise error()

    proc = subprocess.Popen(["true"])
    proc.wait()
    _load_module()._signal_group(proc, signal.SIGKILL, killpg=killpg)


def _lingering_group_member(pidfile: Path) -> list[str]:
    spawn = "import subprocess, sys; open(sys.argv[1], 'w').write(str(subprocess.Popen(['sleep', '30']).pid))"
    return [sys.executable, "-c", spawn, str(pidfile)]


@pytest.mark.needs_process_table
def test_a_signal_landing_after_the_suite_exits_still_kills_its_group_and_records_the_exit(
    tmp_path, env, monkeypatch, capfd
):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    mod = _load_module()
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "member.pid"

    def signalled(_returncode):
        raise mod._Signalled(signal.SIGTERM)

    monkeypatch.setattr(mod, "_exit_code", signalled)
    try:
        rc = mod.main(["run", "--job", str(job), "--", *_lingering_group_member(pidfile)])
        member = int(pidfile.read_text())
        assert rc == 128 + signal.SIGTERM
        assert _until(lambda: not _alive(member))
        rec = json.loads((job / "exit").read_text())
        assert (rec["code"], rec["timed_out"]) == (128 + signal.SIGTERM, False)
    finally:
        _reap(pidfile)


@pytest.mark.needs_process_table
def test_a_signal_landing_in_the_timeout_kill_still_kills_the_group_and_records_the_exit(
    tmp_path, env, monkeypatch, capfd
):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    mod = _load_module()
    job = _job(tmp_path, "j")
    pidfile = tmp_path / "cmd.pid"
    real_kill = mod._kill_group
    calls = []

    def signalled_on_the_first_kill(proc):
        calls.append(1)
        if len(calls) == 1:
            raise mod._Signalled(signal.SIGHUP)
        real_kill(proc)

    monkeypatch.setattr(mod, "_kill_group", signalled_on_the_first_kill)
    try:
        rc = mod.main(["run", "--job", str(job), "--max-seconds", "1", "--", *_hang(pidfile)])
        cmd = int(pidfile.read_text())
        assert rc == 128 + signal.SIGHUP
        assert not _alive(cmd)
        rec = json.loads((job / "exit").read_text())
        assert (rec["code"], rec["timed_out"]) == (128 + signal.SIGHUP, False)
    finally:
        _reap(pidfile)


def _run_bounded(
    job: Path, command: list[str], env: dict, *extra: str, timeout: float = 15
) -> subprocess.CompletedProcess:
    p = _start_run(job, command, env, *extra)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        pytest.fail("run did not finish: it hung")
    return subprocess.CompletedProcess(p.args, p.returncode, out, "")


def test_an_unread_stdout_does_not_keep_the_locks_held_after_the_suite_ends(tmp_path, env):
    job, nxt = _job(tmp_path, "j"), _job(tmp_path, "next")
    marks = tmp_path / "m"
    flood = [sys.executable, "-c", "print('x' * 400000)"]
    p = _start_run(job, flood, env)
    try:
        assert _until((job / "exit").exists)
        w = _wait(job, 10, env)
        assert (w.returncode, w.stdout.split()[:2]) == (0, ["done", "0"])
        p2 = _start_run(nxt, _marker(marks, 0), env)
        p2.communicate(timeout=20)
        assert (p2.returncode, marks.exists()) == (0, True)
    finally:
        p.kill()
        p.communicate()


def test_the_foreground_done_line_is_the_record_that_was_written_not_the_file_now_on_disk(
    tmp_path, env, monkeypatch, capfd
):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    mod = _load_module()
    real_write_exit = mod._write_exit

    def write_then_swap(job, record):
        real_write_exit(job, record)
        (job / "exit").write_text(
            json.dumps({"code": 9, "head": None, "clean": True, "end_head": None, "end_clean": True})
        )

    monkeypatch.setattr(mod, "_write_exit", write_then_swap)
    rc = mod.main(["run", "--job", str(_job(tmp_path, "j")), "--", sys.executable, "-c", "print('hi')"])
    lines = capfd.readouterr().out.splitlines()
    assert rc == 0
    assert lines[0] == "hi"
    assert lines[-1].startswith("done 0 ")


def test_a_git_that_hangs_is_bounded_and_recorded_as_no_head_and_not_clean(tmp_path, env, monkeypatch, capfd):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "git").write_text("#!/bin/sh\nexec sleep 5\n")
    (fake / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    mod = _load_module()
    monkeypatch.setattr(mod, "GIT_TIMEOUT_SECONDS", 0.3)
    job = _job(tmp_path, "j")
    t0 = time.monotonic()
    rc = mod.main(["run", "--job", str(job), "--", sys.executable, "-c", "pass"])
    rec = json.loads((job / "exit").read_text())
    assert rc == 0
    assert time.monotonic() - t0 < 4
    assert (rec["head"], rec["clean"], rec["end_head"], rec["end_clean"]) == (None, False, None, False)


SWAP_LOG = (
    "import os,sys; p,victim,kind=sys.argv[1:4]; os.unlink(p); os.mkfifo(p) if kind=='fifo' else os.symlink(victim,p)"
)


@pytest.mark.parametrize("kind", ["fifo", "symlink"])
def test_an_output_log_swapped_for_a_non_regular_file_is_not_echoed_and_the_done_line_still_prints(tmp_path, env, kind):
    job = _job(tmp_path, "j")
    victim = tmp_path / "victim"
    victim.write_text("SECRET\n")
    r = _run_bounded(job, [sys.executable, "-c", SWAP_LOG, str(job / "output.log"), str(victim), kind], env)
    lines = r.stdout.splitlines()
    assert r.returncode == 0
    assert len(lines) == 1 and lines[0].startswith("done 0 ")


def test_an_output_log_owned_by_another_user_is_not_echoed(tmp_path, capfd):
    mod = _load_module()
    job = _job(tmp_path, "j")
    (job / "output.log").write_text("SECRET\n")
    mod._echo_log(job, lambda: os.getuid() + 1)
    assert capfd.readouterr().out == ""


def test_a_fifo_at_the_lock_file_leaves_the_holder_unknown_without_hanging(tmp_path, env):
    (tmp_path / "lock").mkdir(mode=0o700)
    os.mkfifo(tmp_path / "lock" / "suite-queue.lock")
    job = _job(tmp_path, "queued")
    w = subprocess.run(
        [sys.executable, str(SCRIPT), "wait", "--job", str(job), "--timeout", "0"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert (w.returncode, w.stdout) == (75, "queued behind unknown for 0m\n")


@pytest.mark.parametrize(
    "content, uid_offset, expected",
    [
        (json.dumps({"job": "/a/job"}), 0, "/a/job"),
        (json.dumps({"job": "a" * 500}), 0, "a" * 200),
        ("[" * 60000, 0, "unknown"),
        (json.dumps({"job": "/a/job"}), 1, "unknown"),
    ],
    ids=["plain", "capped-at-200", "deeply-nested", "lock-owned-by-another-user"],
)
def test_the_holder_in_a_queued_line_is_bounded_and_untrusted_input_gives_unknown(
    tmp_path, env, monkeypatch, capfd, content, uid_offset, expected
):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    lock = tmp_path / "lock"
    lock.mkdir(mode=0o700)
    fd = os.open(lock / "suite-queue.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.write(fd, content.encode())
        fcntl.flock(fd, fcntl.LOCK_EX)
        job = _job(tmp_path, "queued")
        rc = _load_module().main(
            ["wait", "--job", str(job), "--timeout", "0"], getuid=lambda: os.getuid() + uid_offset
        )
    finally:
        os.close(fd)
    assert (rc, capfd.readouterr().out) == (75, f"queued behind {expected} for 0m\n")



def _slots_config(env: dict, text: str) -> Path:
    d = Path(env["CRAFT_SUITE_QUEUE_DIR"])
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = d / "suite-queue.json"
    path.write_text(text)
    return path


@pytest.mark.parametrize("slots", [2, 3])
def test_runs_overlap_up_to_the_configured_slots_and_the_next_waits_for_one_to_end(tmp_path, env, slots):
    _slots_config(env, json.dumps({"slots": slots}))
    first = [tmp_path / f"m{i}" for i in range(slots)]
    procs = []
    for i, marks in enumerate(first):
        procs.append(_start_run(_job(tmp_path, f"j{i}"), _marker(marks, 1.5), env))
        assert _until(marks.exists)
    last = tmp_path / "last"
    procs.append(_start_run(_job(tmp_path, "jlast"), _marker(last, 0), env))
    assert all(p.wait(timeout=60) == 0 for p in procs)
    starts = [_times(m)["start"] for m in first]
    ends = [_times(m)["end"] for m in first]
    assert max(starts) < min(ends)
    assert _times(last)["start"] >= min(ends)


@pytest.mark.parametrize(
    "text",
    ["not json", '{"slots": 0}', '{"slots": "2"}', '{"slots": true}', '{"slots": 2.5}', "[2]", '{"slots": 65}'],
)
def test_an_unusable_slots_config_runs_one_suite_at_a_time_and_says_so(tmp_path, env, text):
    path = _slots_config(env, text)
    marks1, marks2 = tmp_path / "m1", tmp_path / "m2"
    p1 = _start_run(_job(tmp_path, "j1"), _marker(marks1, 0.6), env)
    assert _until(marks1.exists)
    p2 = _start_run(_job(tmp_path, "j2"), _marker(marks2, 0), env)
    out1, _ = p1.communicate(timeout=60)
    p2.wait(timeout=60)
    assert _times(marks2)["start"] >= _times(marks1)["end"]
    assert f"queue: ignoring {path}; running one suite at a time" in out1.splitlines()


def test_a_symlinked_slots_config_is_not_followed(tmp_path, env):
    real = tmp_path / "elsewhere.json"
    real.write_text(json.dumps({"slots": 2}))
    d = Path(env["CRAFT_SUITE_QUEUE_DIR"])
    d.mkdir(mode=0o700, parents=True)
    (d / "suite-queue.json").symlink_to(real)
    marks1, marks2 = tmp_path / "m1", tmp_path / "m2"
    p1 = _start_run(_job(tmp_path, "j1"), _marker(marks1, 0.6), env)
    assert _until(marks1.exists)
    p2 = _start_run(_job(tmp_path, "j2"), _marker(marks2, 0), env)
    assert p1.wait(timeout=60) == 0 and p2.wait(timeout=60) == 0
    assert _times(marks2)["start"] >= _times(marks1)["end"]


def test_a_queued_job_names_the_longest_running_holder_when_every_slot_is_taken(tmp_path, env):
    _slots_config(env, json.dumps({"slots": 2}))
    older, newer, queued = _job(tmp_path, "older"), _job(tmp_path, "newer"), _job(tmp_path, "queued")
    m1, m2 = tmp_path / "m1", tmp_path / "m2"
    p1 = _start_run(older, _marker(m1, 4), env)
    assert _until(m1.exists)
    time.sleep(0.2)
    p2 = _start_run(newer, _marker(m2, 4), env)
    assert _until(m2.exists)
    p3 = _start_run(queued, _marker(tmp_path / "m3", 0), env)
    assert _until(lambda: (queued / "queued-at").exists())
    w = _wait(queued, 1, env)
    for p in (p1, p2, p3):
        p.wait(timeout=60)
    assert (w.returncode, w.stdout.strip()) == (75, f"queued behind {older} for 0m")


def test_a_run_holding_the_original_lock_file_keeps_the_first_slot(tmp_path, env):
    _slots_config(env, json.dumps({"slots": 2}))
    fd = os.open(Path(env["CRAFT_SUITE_QUEUE_DIR"]) / "suite-queue.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        marks1, marks2 = tmp_path / "m1", tmp_path / "m2"
        p1 = _start_run(_job(tmp_path, "j1"), _marker(marks1, 0.8), env)
        assert _until(marks1.exists)
        p2 = _start_run(_job(tmp_path, "j2"), _marker(marks2, 0), env)
        assert p1.wait(timeout=60) == 0 and p2.wait(timeout=60) == 0
    finally:
        os.close(fd)
    assert _times(marks2)["start"] >= _times(marks1)["end"]
