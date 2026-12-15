"""`portage eval start | wait` on the local backend.

Every test drives the real ``dispatch.main(["eval", ...])`` with ``--backend local`` (so it holds
when run from inside the sandbox), a stub runner pinned through ``PORTAGE_EVAL_RUNNER``, and the
real detached worker. The stub blocks on files in a control directory the test releases, so the
tests can observe a request mid-run. A started worker lives as long as the pytest process does.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)
from _portage_cli import contained_tempdir  # noqa: F401  (autouse fixture)

from portage.cli import dispatch
from portage.eval_core import execute
from portage.eval_command import local, request
from portage.eval_gate import sandbox as gate_sandbox

FIXTURES = Path(__file__).parent / "fixtures" / "eval_runner"
ID = re.compile(r"^local-[a-z0-9]{12}$")
MAPPING = {
    "schema_version": 1,
    "runner": {"model": "sonnet", "allow_tools": ["Read"], "max_cost_usd": 2.0},
    "cases": {name: {"measures": ["skills"]} for name in ("c1", "c2", "c3")},
}

STUB = '''#!{python}
import fcntl, json, os, subprocess, sys, time
CTL, FIX = {ctl!r}, {fixtures!r}
argv = sys.argv
canary = "--eval-dir" in argv
case = "sandbox-write" if canary else argv[argv.index("--case") + 1]
out = argv[argv.index("--json") + 1]
asked = int(argv[argv.index("--runs") + 1])


def flag(name):
    path = os.path.join(CTL, name)
    return open(path).read().strip() if os.path.exists(path) else None


open(os.path.join(CTL, "canary-started" if canary else "case-started-" + case), "a").write(
    str(os.getpid()) + "\\n")
mode = flag("canary-mode" if canary else "mode-" + case) or "pass"
if not canary and flag("hold") is not None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", CTL])
    open(os.path.join(CTL, "child.pid"), "w").write(str(child.pid))
    owner = open(os.path.join(CTL, "owner.lock"), "a")
    honours_owner = flag("hold-ignores-owner") is None
    while not os.path.exists(os.path.join(CTL, "release")):
        if honours_owner:
            try:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                time.sleep(0.02)
                continue
            child.kill()
            sys.exit(1)
        time.sleep(0.02)
fixture = {{"pass": "scored_pass", "fail": "scored_fail", "err": "unrunnable_timeout"}}[mode]
run = json.load(open(os.path.join(FIX, fixture + ".json")))["cases"][0]["arms"]["with"][0]
doc = json.load(open(os.path.join(FIX, "scored_pass.json")))
doc["cases"][0]["arms"]["with"] = [run] * asked
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump(doc, open(out, "w"))
'''


def until(predicate, seconds=30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("timed out waiting for the condition")


class Ws:
    def __init__(self, tmp_path, home, capsys):
        self.home, self.capsys = home, capsys
        self.ctl = tmp_path / "ctl"
        self.ctl.mkdir()
        self.owner = open(self.ctl / OWNER_LOCK, "w")
        fcntl.flock(self.owner, fcntl.LOCK_EX)
        self.repo = tmp_path / "repo"
        plugin = self.repo / "plugins" / "p"
        (plugin / "skills").mkdir(parents=True)
        (plugin / "skills" / "x.md").write_text("x")
        for name in MAPPING["cases"]:
            (plugin / "evals" / name).mkdir(parents=True)
            (plugin / "evals" / name / "case.yaml").write_text("name: x\n")
        (plugin / "evals" / "eval-gate.json").write_text(json.dumps(MAPPING))
        self.stub = tmp_path / "runner"
        self.stub.write_text(STUB.format(python=sys.executable, ctl=str(self.ctl),
                                         fixtures=str(FIXTURES)))
        self.stub.chmod(0o755)

    def disown(self):
        self.owner.close()

    def started_pids(self, case):
        return [int(token) for token in (self.ctl / f"case-started-{case}").read_text().split()]

    def runner_pids(self):
        pids = []
        for path in sorted(self.ctl.glob("case-started-*")) + sorted(self.ctl.glob("canary-started")):
            pids += [int(token) for token in path.read_text().split()]
        return pids

    def set(self, name, value=""):
        (self.ctl / name).write_text(value)

    def release(self):
        self.set("release")

    def count(self, name):
        path = self.ctl / name
        return len(path.read_text().split()) if path.exists() else 0

    def main(self, *argv):
        self.capsys.readouterr()
        rc = dispatch.main(list(argv))
        out = self.capsys.readouterr()
        return rc, out.out, out.err

    def start(self, *cases, plugin="plugins/p", extra=()):
        argv = ["eval", "start", "--repo", str(self.repo), "--plugin", plugin,
                "--backend", "local", *extra]
        for c in cases:
            argv += ["--case", c]
        return self.main(*argv)

    def started(self, *cases, extra=()):
        rc, out, err = self.start(*cases, extra=extra)
        assert rc == 0, (out, err)
        return re.search(r"^request: (\S+)$", out, re.M).group(1)

    def wait(self, request_id, seconds=60):
        return self.main("eval", "wait", request_id, "--timeout-seconds", str(seconds))

    @property
    def eval_root(self):
        return self.home / ".local" / "state" / "portage" / "eval"

    def req(self, request_id):
        return self.eval_root / request_id

    def worker_pid(self, request_id):
        return int((self.req(request_id) / "worker.pid").read_text())

    def case_result(self, request_id, case):
        return json.loads((self.req(request_id) / "results" / f"{case}.json").read_text())


# Exemption from Axiom 6 (docs/vision.md section 6): these tests write outside tmp_path, into the real
# ~/.cache. The worker always runs with strict_tmp, which derives the runner's temp base from HOME and
# drops XDG_CACHE_HOME; a base under /tmp is refused and the per-call path outside /tmp is capped at
# 51 characters. pytest's tmp_path and macOS's $TMPDIR are far longer, so the throwaway HOME must be a
# short path under the real ~/.cache (~/.cache/eXXX). Leftovers are removed two ways: the fixture's
# finally removes its home after reaping the runners, and each _short_home call first removes sibling
# e??? homes whose owner marker names a process that no longer exists (a live owner, or an unmarked
# directory, is never touched), so a run killed without cleanup is swept by the next one.
HOME_LIMIT = 30
HOME_NAME = re.compile(r"e[0-9a-f]{3}")
OWNER_MARKER = ".portage-eval-test-owner"
OWNER_MARKER_PREFIX = "portage-eval-test-owner pid="
OWNER_LOCK = "owner.lock"


def _marker_text(pid):
    return f"{OWNER_MARKER_PREFIX}{pid}\n"


def _owner_is_gone(marker):
    try:
        text = marker.read_text()
        if marker.is_symlink() or not text.startswith(OWNER_MARKER_PREFIX):
            return False
        os.kill(int(text[len(OWNER_MARKER_PREFIX):]), 0)
    except (OSError, ValueError) as err:
        return isinstance(err, ProcessLookupError)
    return False


def _sweep_dead_homes(base):
    if not base.is_dir():
        return
    for home in base.iterdir():
        if (HOME_NAME.fullmatch(home.name) and (home / ".claude").is_dir()
                and _owner_is_gone(home / OWNER_MARKER)):
            shutil.rmtree(home, ignore_errors=True)


def _short_home(base=None):
    base = Path.home() / ".cache" if base is None else base
    _sweep_dead_homes(base)
    for _ in range(64):
        home = base / ("e" + uuid.uuid4().hex[:3])
        if len(str(home)) > HOME_LIMIT:
            pytest.fail(f"the throwaway home {home} is {len(str(home))} characters; the runner's "
                        f"51-character temp path outside /tmp needs at most {HOME_LIMIT}")
        try:
            (home / ".claude").mkdir(parents=True)
        except FileExistsError:
            continue
        (home / OWNER_MARKER).write_text(_marker_text(os.getpid()))
        return home
    pytest.fail(f"no unused throwaway home under {base}")


def _command_line(pid, proc_root=Path("/proc")):
    """The argv of ``pid`` joined by spaces, or "" when it cannot be read. Never the environment: runners
    inherit PORTAGE_EVAL_RUNNER, so an environment match would name every descendant."""
    if proc_root.is_dir():
        try:
            return (proc_root / str(pid) / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            return ""
    if sys.platform != "darwin":
        return ""
    try:
        import ctypes
        import ctypes.util

        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        libc.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                                ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
        libc.sysctl.restype = ctypes.c_int
        mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2: ps is not runnable in the sandbox
        size = ctypes.c_size_t(0)
        if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0):
            return ""
        buf = ctypes.create_string_buffer(size.value)
        if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0):
            return ""
        raw = buf.raw[:size.value]
        argc = int.from_bytes(raw[:4], sys.byteorder)
        rest = raw[4:]
        rest = rest[rest.index(b"\0"):].lstrip(b"\0")  # skip the executable path and its padding
        return " ".join(arg.decode(errors="replace") for arg in rest.split(b"\0")[:argc])
    except (AttributeError, OSError, ValueError, ctypes.ArgumentError):
        return ""


def _own_live_runners(ws):
    return [pid for pid in ws.runner_pids() if str(ws.stub) in _command_line(pid)]


def _is_worker_group(pgid, request_dir):
    """True only for a live group leader that is this request's worker: its argv carries the request
    directory (the worker is started as ``python -c <bootstrap> <roots> <request dir> <lock>``). A pid
    read from worker.pid is otherwise untrusted: it may be 0, 1, this process, or since reused."""
    return (pgid > 1 and pgid not in (os.getpid(), os.getpgrp()) and _alive(pgid)
            and str(request_dir) in _command_line(pgid))


def _kill_worker_group(pgid, request_dir):
    if _is_worker_group(pgid, request_dir):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, signal.SIGKILL)


def _kill_runner_group(ws, pid):
    if _alive(pid) and str(ws.stub) in _command_line(pid):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGKILL)


def _reap(ws):
    groups = []
    if ws.eval_root.exists():
        for pidfile in ws.eval_root.glob("*/worker.pid"):
            try:
                pgid = int(pidfile.read_text())
            except (ValueError, OSError):
                continue
            if _is_worker_group(pgid, pidfile.parent):
                groups.append(pgid)
    for pgid in groups:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, signal.SIGKILL)
    ws.disown()
    runners = _own_live_runners(ws)
    for pgid in runners:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, signal.SIGKILL)
    with contextlib.suppress(OSError, ValueError):
        helper = int((ws.ctl / "child.pid").read_text())
        if _alive(helper) and str(ws.ctl) in _command_line(helper):
            os.kill(helper, signal.SIGKILL)
    for pid in runners:
        with contextlib.suppress(AssertionError):
            until(lambda: not _alive(pid), 5)
    for pgid in groups:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.waitpid(pgid, os.WNOHANG)
            except ChildProcessError:
                pass
            try:
                os.killpg(pgid, 0)
            except (ProcessLookupError, PermissionError):
                break
            time.sleep(0.01)


@contextlib.contextmanager
def _workspace(tmp_path, monkeypatch, capsys):
    home = _short_home()
    try:
        for var in ("XDG_STATE_HOME", "XDG_CACHE_HOME", "CLAUDE_CONFIG_DIR", "SANDBOX_RUNTIME"):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("HOME", str(home))
        w = Ws(tmp_path, home, capsys)
        w.acct = tmp_path / "acct"
        (w.acct / ".local" / "state" / "outpost" / "db").mkdir(parents=True)
        monkeypatch.setattr(gate_sandbox, "account_home", lambda: w.acct)
        monkeypatch.setenv("PORTAGE_EVAL_RUNNER", str(w.stub))
        try:
            yield w
        finally:
            _reap(w)
    finally:
        shutil.rmtree(home, ignore_errors=True)


@pytest.fixture
def ws(tmp_path, monkeypatch, capsys):
    with _workspace(tmp_path, monkeypatch, capsys) as w:
        yield w


class TestThrowawayHome:
    def test_a_home_that_fits_the_runner_temp_limit_is_created_and_usable(self):
        home = _short_home()
        try:
            assert len(str(home)) <= HOME_LIMIT and (home / ".claude").is_dir()
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def test_a_home_too_long_for_the_runner_temp_limit_fails_naming_the_length_and_creates_nothing(
            self, tmp_path):
        base = tmp_path / ("x" * HOME_LIMIT)
        with pytest.raises(pytest.fail.Exception, match=r"is \d+ characters") as raised:
            _short_home(base)
        assert f"is {len(str(base)) + 5} characters" in str(raised.value)
        assert not base.exists()

    @pytest.fixture
    def long_base_allowed(self, monkeypatch):
        monkeypatch.setattr(sys.modules[__name__], "HOME_LIMIT", 10_000)

    def test_a_new_home_is_marked_with_its_owner_and_survives_a_later_call_from_that_owner(
            self, tmp_path, long_base_allowed):
        first = _short_home(tmp_path)
        assert (first / OWNER_MARKER).read_text() == _marker_text(os.getpid())
        _short_home(tmp_path)
        assert first.is_dir()

    def test_a_call_removes_only_the_homes_whose_owner_has_exited(self, tmp_path, long_base_allowed):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        dead, live, unmarked = tmp_path / "eaaa", tmp_path / "ebbb", tmp_path / "eccc"
        for home in (dead, live, unmarked):
            (home / ".claude").mkdir(parents=True)
        (dead / OWNER_MARKER).write_text(_marker_text(gone.pid))
        (live / OWNER_MARKER).write_text(_marker_text(os.getpid()))
        _short_home(tmp_path)
        assert not dead.exists()
        assert live.is_dir() and unmarked.is_dir()

    @pytest.mark.parametrize("name, marker, framed, has_claude, symlinked_marker", [
        ("etcd", ".owner", False, True, False),
        ("eabc", ".owner", False, True, False),
        ("eabc", OWNER_MARKER, False, True, False),
        ("eabc", OWNER_MARKER, True, False, False),
        ("ezzz", OWNER_MARKER, True, True, False),
        ("eabcd", OWNER_MARKER, True, True, False),
        ("eabc", OWNER_MARKER, True, True, True),
    ], ids=["generic-owner-file-in-etcd", "generic-owner-file-in-a-home-shaped-name",
            "marker-without-the-fixed-prefix", "no-claude-child", "non-hex-name", "name-too-long",
            "symlinked-marker"])
    def test_a_directory_that_is_not_exactly_a_marked_throwaway_home_is_kept_though_its_owner_is_gone(
            self, tmp_path, long_base_allowed, name, marker, framed, has_claude, symlinked_marker):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        kept = tmp_path / name
        kept.mkdir()
        if has_claude:
            (kept / ".claude").mkdir()
        unframed = "x" * len(OWNER_MARKER_PREFIX) + f"{gone.pid}\n"
        text = _marker_text(gone.pid) if framed else unframed if marker == OWNER_MARKER else f"{gone.pid}\n"
        if symlinked_marker:
            (tmp_path / "elsewhere").write_text(text)
            (kept / marker).symlink_to(tmp_path / "elsewhere")
        else:
            (kept / marker).write_text(text)
        _short_home(tmp_path)
        assert kept.is_dir()

    def test_a_home_whose_owner_cannot_be_checked_or_whose_marker_is_unreadable_is_kept(
            self, tmp_path, monkeypatch, long_base_allowed):
        denied, garbled = tmp_path / "eaaa", tmp_path / "ebbb"
        for home, marker in ((denied, _marker_text(999999)), (garbled, _marker_text("not-a-pid"))):
            (home / ".claude").mkdir(parents=True)
            (home / OWNER_MARKER).write_text(marker)

        def refuse(pid, sig):
            raise PermissionError(pid)

        monkeypatch.setattr(os, "kill", refuse)
        _short_home(tmp_path)
        assert denied.is_dir() and garbled.is_dir()

    def test_the_home_is_removed_when_the_test_using_it_fails(self, tmp_path, monkeypatch, capsys):
        with pytest.raises(RuntimeError):
            with _workspace(tmp_path, monkeypatch, capsys) as w:
                home = w.home
                assert home.exists()
                raise RuntimeError("the test body failed")
        assert not home.exists()


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


class TestCommandLine:
    def test_a_failed_read_where_proc_exists_names_no_command_line_instead_of_asking_sysctl(
            self, tmp_path):
        assert _command_line(os.getpid(), proc_root=tmp_path) == ""

    def test_a_command_line_holds_the_arguments_and_never_the_inherited_environment(self):
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", "argv-marker-7q"],
            env={**os.environ, "PORTAGE_EVAL_RUNNER": "env-marker-7q"})
        try:
            until(lambda: "argv-marker-7q" in _command_line(child.pid))
            assert "env-marker-7q" not in _command_line(child.pid)
        finally:
            child.kill()
            child.wait()


class TestRunnerReaping:
    def test_a_live_process_that_belongs_to_another_user_counts_as_alive(self):
        assert _alive(1)

    def test_the_cleanup_signals_a_live_group_that_runs_the_workspace_stub_and_spares_any_other(
            self, ws):
        ours = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", str(ws.stub)],
                                start_new_session=True)
        stranger = subprocess.Popen(["sleep", "60"], start_new_session=True)
        try:
            until(lambda: str(ws.stub) in _command_line(ours.pid))
            _kill_runner_group(ws, stranger.pid)
            _kill_runner_group(ws, ours.pid)
            until(lambda: ours.poll() is not None, 10)
            assert stranger.poll() is None
        finally:
            for proc in (ours, stranger):
                proc.kill()
                proc.wait()

    def test_leaving_the_workspace_kills_a_held_runner_that_leads_its_own_group(
            self, tmp_path, monkeypatch, capsys):
        with _workspace(tmp_path, monkeypatch, capsys) as w:
            w.set("hold")
            w.started("c1")
            until(lambda: w.count("case-started-c1"))
            (pid,) = w.started_pids("c1")
        try:
            until(lambda: not _alive(pid), 10)
        finally:
            _kill_runner_group(w, pid)

    def test_leaving_the_workspace_kills_a_held_runner_that_ignores_the_owner_lock(
            self, tmp_path, monkeypatch, capsys):
        with _workspace(tmp_path, monkeypatch, capsys) as w:
            w.set("hold")
            w.set("hold-ignores-owner")
            w.started("c1")
            until(lambda: w.count("case-started-c1"))
            (pid,) = w.started_pids("c1")
            assert _alive(pid)
        try:
            until(lambda: not _alive(pid), 10)
        finally:
            _kill_runner_group(w, pid)

    def test_a_failing_test_body_still_kills_a_held_runner(self, tmp_path, monkeypatch, capsys):
        pids = []
        with pytest.raises(RuntimeError):
            with _workspace(tmp_path, monkeypatch, capsys) as w:
                w.set("hold")
                w.started("c1")
                until(lambda: w.count("case-started-c1"))
                pids.extend(w.started_pids("c1"))
                raise RuntimeError("the test body failed")
        try:
            until(lambda: not _alive(pids[0]), 10)
        finally:
            _kill_runner_group(w, pids[0])

    def test_leaving_the_workspace_spares_a_live_unrelated_group_leader_whose_pid_a_dead_runner_left_behind(
            self, tmp_path, monkeypatch, capsys):
        stranger = subprocess.Popen(["sleep", "60"], start_new_session=True)
        try:
            with _workspace(tmp_path, monkeypatch, capsys) as w:
                (w.ctl / "case-started-c1").write_text(f"{stranger.pid}\n")
            assert stranger.poll() is None
        finally:
            stranger.kill()
            stranger.wait()

    def test_leaving_the_workspace_spares_a_live_unrelated_group_leader_recorded_as_a_worker_pid(
            self, tmp_path, monkeypatch, capsys):
        stranger = subprocess.Popen(["sleep", "60"], start_new_session=True)
        try:
            with _workspace(tmp_path, monkeypatch, capsys) as w:
                request = w.eval_root / "local-strangerpid1"
                request.mkdir(parents=True)
                (request / "worker.pid").write_text(f"{stranger.pid}\n")
            assert stranger.poll() is None
        finally:
            stranger.kill()
            stranger.wait()

    def test_leaving_the_workspace_spares_a_live_unrelated_process_recorded_as_the_held_runners_child(
            self, tmp_path, monkeypatch, capsys):
        stranger = subprocess.Popen(["sleep", "60"], start_new_session=True)
        try:
            with _workspace(tmp_path, monkeypatch, capsys) as w:
                (w.ctl / "child.pid").write_text(str(stranger.pid))
            assert stranger.poll() is None
        finally:
            stranger.kill()
            stranger.wait()

    def test_leaving_the_workspace_kills_the_helper_a_finished_runner_left_behind(
            self, tmp_path, monkeypatch, capsys):
        with _workspace(tmp_path, monkeypatch, capsys) as w:
            w.set("hold")
            request_id = w.started("c1")
            until(lambda: (w.ctl / "child.pid").exists())
            child = int((w.ctl / "child.pid").read_text())
            w.release()
            rc, out, _ = w.wait(request_id)
            assert rc == 0 and "case c1: pass" in out
            assert _alive(child)
        try:
            until(lambda: not _alive(child), 10)
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                if str(w.ctl) in _command_line(child):
                    os.kill(child, signal.SIGKILL)

    def test_leaving_the_workspace_kills_the_worker_it_started(self, tmp_path, monkeypatch, capsys):
        with _workspace(tmp_path, monkeypatch, capsys) as w:
            w.set("hold")
            w.set("hold-ignores-owner")
            request_id = w.started("c1")
            until(lambda: w.count("case-started-c1"))
            worker = w.worker_pid(request_id)
            os.kill(worker, signal.SIGSTOP)
            assert _alive(worker)
        try:
            assert not _alive(worker)
        finally:
            _kill_worker_group(worker, w.req(request_id))

    def test_a_held_runner_exits_by_itself_when_its_owner_dies_without_teardown(
            self, ws):
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import fcntl, sys, time\n"
             "f = open(sys.argv[1], 'a')\n"
             "fcntl.flock(f, fcntl.LOCK_EX)\n"
             "print('locked', flush=True)\n"
             "time.sleep(300)\n", str(ws.ctl / OWNER_LOCK)],
            stdout=subprocess.PIPE, text=True)
        try:
            ws.disown()
            assert holder.stdout.readline().strip() == "locked"
            ws.set("hold")
            ws.started("c1")
            until(lambda: ws.count("case-started-c1"))
            (pid,) = ws.started_pids("c1")
            assert _alive(pid)
            holder.kill()
            holder.wait()
            until(lambda: not _alive(pid), 10)
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()


class TestStart:
    def test_start_returns_the_identifier_while_the_stub_is_still_blocked_and_the_request_later_finishes(self, ws):
        ws.set("hold")
        rc, out, _ = ws.start("c1")
        assert rc == 0
        request_id = re.search(r"^request: (\S+)$", out, re.M).group(1)
        assert ID.match(request_id)
        until(lambda: ws.count("case-started-c1"))
        assert not (ws.req(request_id) / "result.json").exists()
        ws.release()
        rc, out, _ = ws.wait(request_id)
        assert rc == 0
        assert "case c1: pass" in out

    def test_a_started_request_prints_the_paste_ready_wait_command(self, ws):
        ws.set("hold")
        rc, out, _ = ws.start("c1")
        request_id = re.search(r"^request: (\S+)$", out, re.M).group(1)
        assert rc == 0
        assert f"wait: portage eval wait {request_id}" in out.splitlines()

    def test_the_request_directory_is_private_and_records_the_request_and_the_worker(self, ws):
        ws.set("hold")
        request_id = ws.started("c1", "c2")
        req = ws.req(request_id)
        assert stat.S_IMODE(os.stat(req).st_mode) == 0o700
        doc = json.loads((req / "request.json").read_text())
        assert doc["backend"] == "local"
        assert doc["repo"] == str(ws.repo) and doc["plugin_root"] == "plugins/p"
        assert [c["case"] for c in doc["cases"]] == ["c1", "c2"]
        assert doc["cases"][0]["runs"] == 3 and doc["cases"][0]["pass_at"] == 2
        assert doc["cases"][0]["runner"] == MAPPING["runner"]
        os.kill(ws.worker_pid(request_id), 0)

    def test_two_named_cases_run_and_the_third_in_the_mapping_does_not(self, ws):
        request_id = ws.started("c1", "c2")
        rc, out, _ = ws.wait(request_id)
        assert rc == 0
        assert "case c1: pass" in out and "case c2: pass" in out and "case c3" not in out
        assert ws.count("case-started-c1") == 1 and ws.count("case-started-c2") == 1
        assert ws.count("case-started-c3") == 0

    def test_an_undeclared_case_is_refused_by_name_and_creates_no_request_directory(self, ws):
        rc, out, err = ws.start("c1", "nope")
        assert rc == 2
        assert "nope" in err and "request:" not in out
        assert not ws.eval_root.exists() or list(ws.eval_root.iterdir()) == []
        assert ws.count("case-started-c1") == 0

    @pytest.mark.parametrize("plugin", ["../x", "/etc", "plugins/missing"])
    def test_a_plugin_root_that_leaves_the_repo_or_has_no_mapping_is_refused(self, ws, plugin):
        rc, out, err = ws.start("c1", plugin=plugin)
        assert rc == 2 and "request:" not in out and err

    def test_a_plugin_root_with_dotdot_that_reaches_a_real_plugin_outside_the_repo_is_refused(self, ws, tmp_path):
        shutil.copytree(ws.repo / "plugins" / "p", tmp_path / "outside")
        rc, out, err = ws.start("c1", plugin="../outside")
        assert rc == 2 and "request:" not in out

    def test_a_plugin_root_symlinked_out_of_the_repo_is_refused(self, ws, tmp_path):
        outside = tmp_path / "outside"
        shutil.copytree(ws.repo / "plugins" / "p", outside)
        (ws.repo / "plugins" / "link").symlink_to(outside)
        rc, out, err = ws.start("c1", plugin="plugins/link")
        assert rc == 2 and "request:" not in out

    @pytest.mark.parametrize("content", [json.dumps(MAPPING), json.dumps({"SECRET_KEY_NAME": "x"}), "{nope"])
    def test_a_mapping_file_symlinked_out_of_the_repo_is_refused_before_it_is_read(
            self, ws, tmp_path, content):
        outside = tmp_path / "outside-mapping.json"
        outside.write_text(content)
        mapping = ws.repo / "plugins" / "p" / "evals" / "eval-gate.json"
        mapping.unlink()
        mapping.symlink_to(outside)
        rc, out, err = ws.start("c1")
        assert rc == 2 and "request:" not in out
        assert "leaves the repo" in err
        assert "SECRET_KEY_NAME" not in err and "nope" not in err
        assert ws.count("canary-started") == 0

    def _declare(self, ws, branches=("skills/b.md",)):
        plugin = ws.repo / "plugins" / "p"
        (plugin / "rules").mkdir()
        (plugin / "rules" / "core.md").write_text("core\n")
        (plugin / "skills" / "e.md").write_text(
            "Read `../rules/core.md` now and follow it in full.\n\nRead `b.md` now and follow it in full.\n")
        (plugin / "skills" / "b.md").write_text("Applies when B.\n")
        (plugin / "evals" / "decl").mkdir()
        (plugin / "evals" / "decl" / "case.yaml").write_text("name: x\n")
        mapping = {**MAPPING, "cases": {**MAPPING["cases"],
                                        "decl": {"entry": "skills/e.md", "branches": list(branches)}}}
        (plugin / "evals" / "eval-gate.json").write_text(json.dumps(mapping))

    def test_a_declared_case_starts_and_start_reports_the_files_derived_from_its_entry(self, ws):
        self._declare(ws)
        ws.set("hold")
        rc, out, err = ws.start("decl")
        assert rc == 0, err
        assert "derived: plugins/p decl: skills/e.md, skills/b.md, rules/core.md" in out.splitlines()
        assert re.search(r"^request: local-[a-z0-9]{12}$", out, re.M)

    @pytest.mark.parametrize("rules", [19, 20, 21])
    def test_start_prints_at_most_twenty_derived_files_then_how_many_more(self, ws, rules):
        self._declare(ws)
        plugin = ws.repo / "plugins" / "p"
        names = [f"rules/r{i}.md" for i in range(rules)]
        for n in names:
            (plugin / n).write_text("r\n")
        (plugin / "skills" / "e.md").write_text("Read " + ", ".join(f"`{n}`" for n in names) + ".\n")
        (plugin / "evals" / "eval-gate.json").write_text(json.dumps(
            {**MAPPING, "cases": {**MAPPING["cases"], "decl": {"entry": "skills/e.md"}}}))
        ws.set("hold")
        rc, out, err = ws.start("decl")
        assert rc == 0, err
        line = next(ln for ln in out.splitlines() if ln.startswith("derived:"))
        files = ["skills/e.md", *names]
        more = f", ... (+{len(files) - 20} more)" if len(files) > 20 else ""
        assert line == f"derived: plugins/p decl: {', '.join(files[:20])}{more}"

    def test_a_hand_written_case_starts_with_no_derived_line(self, ws):
        self._declare(ws)
        ws.set("hold")
        rc, out, _ = ws.start("c1")
        assert rc == 0 and "derived:" not in out

    def test_a_declared_case_whose_entry_does_not_load_its_branch_is_refused_naming_both(self, ws):
        self._declare(ws)
        (ws.repo / "plugins" / "p" / "skills" / "e.md").write_text("Read `rules/core.md`.\n")
        rc, out, err = ws.start("decl")
        assert rc == 2 and "request:" not in out
        assert ("eval start: case 'decl': entry 'skills/e.md' does not load the declared branch "
                "'skills/b.md'") in err
        assert ws.count("case-started-decl") == 0

    def test_a_mapping_that_does_not_load_is_refused_naming_the_file(self, ws):
        (ws.repo / "plugins" / "p" / "evals" / "eval-gate.json").write_text("{nope")
        rc, out, err = ws.start("c1")
        assert rc == 2 and "eval-gate.json" in err

    def test_a_start_that_cannot_create_its_request_is_not_run_runner_broken_with_exit_3(self, ws):
        state = ws.home / ".local" / "state"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text("a file where the state directory should be")
        rc, out, err = ws.start("c1")
        assert rc == 3
        assert "not run: runner-broken" in out and "next step: stop and report" in out
        assert "request:" not in out


def _replace_atomically(path, doc):
    """Rewrite a request.json the detached worker may be reading, so it sees the old file or the new, never half."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc))
    os.replace(tmp, path)


class TestStartBuildSessionRuns:
    """The mapping's runner.build_session_runs reduces runs (and the model) for a build session; the flags undo it."""

    BAR = {"runs": 3, "pass_at": 2}

    def _mapping(self, ws, setting=1, push=True):
        runner = {"model": "opus", "allow_tools": ["Read"], "max_cost_usd": 2.0}
        if push:
            runner["push_model"] = "haiku"
        if setting is not None:
            runner["build_session_runs"] = setting
        doc = {"schema_version": 1, "runner": runner, "cases": {
            "c1": {"measures": ["skills"], **self.BAR},
            "c2": {"measures": ["skills"], **self.BAR, "needs_merge_model": "judged on the merge model"},
        }}
        (ws.repo / "plugins" / "p" / "evals" / "eval-gate.json").write_text(json.dumps(doc))
        return runner

    def _request_case(self, ws, case="c1", extra=()):
        request_id = ws.started(case, extra=extra)
        return json.loads((ws.req(request_id) / "request.json").read_text())["cases"][0]

    def test_an_opted_in_mapping_runs_one_run_on_the_push_model_and_records_the_mappings_bar(self, ws):
        self._mapping(ws)
        case = self._request_case(ws)
        assert (case["runs"], case["pass_at"]) == (1, 1)
        assert case["runner"] == {"model": "haiku", "allow_tools": ["Read"], "max_cost_usd": 2.0}
        assert (case["mapping_runs"], case["mapping_pass_at"]) == (3, 2)

    @pytest.mark.parametrize("extra", [(), ("--merge-model",), ("--full-bar",), ("--merge-model", "--full-bar")])
    def test_a_mapping_without_the_setting_keeps_todays_request_shape_including_push_model(self, ws, extra):
        runner = self._mapping(ws, setting=None)
        case = self._request_case(ws, extra=extra)
        assert case == {"case": "c1", "runs": 3, "pass_at": 2, "runner": runner}

    def test_an_opted_in_case_marked_needs_merge_model_runs_on_the_merge_model_without_the_flag(self, ws):
        self._mapping(ws)
        assert self._request_case(ws, "c2")["runner"]["model"] == "opus"

    def test_merge_model_keeps_the_reduced_runs_and_uses_the_merge_model(self, ws):
        self._mapping(ws)
        case = self._request_case(ws, extra=("--merge-model",))
        assert (case["runs"], case["pass_at"], case["runner"]["model"]) == (1, 1, "opus")
        assert (case["mapping_runs"], case["mapping_pass_at"]) == (3, 2)

    def test_full_bar_gives_the_mappings_runs_and_pass_at_on_the_push_model(self, ws):
        self._mapping(ws)
        case = self._request_case(ws, extra=("--full-bar",))
        assert (case["runs"], case["pass_at"], case["runner"]["model"]) == (3, 2, "haiku")
        assert "mapping_runs" not in case and "mapping_pass_at" not in case

    def test_merge_model_with_full_bar_is_todays_request(self, ws):
        self._mapping(ws)
        case = self._request_case(ws, extra=("--merge-model", "--full-bar"))
        assert case == {"case": "c1", "runs": 3, "pass_at": 2, "runner": {
            "model": "opus", "allow_tools": ["Read"], "max_cost_usd": 2.0}}

    @pytest.mark.parametrize("setting, expected", [(5, (3, 2, False)), (3, (3, 2, False)), (2, (2, 2, True))],
                             ids=["above", "equal", "one-below"])
    def test_a_setting_at_or_above_the_cases_runs_changes_nothing_and_below_it_reduces(self, ws, setting, expected):
        self._mapping(ws, setting=setting)
        case = self._request_case(ws)
        runs, pass_at, reduced = expected
        assert (case["runs"], case["pass_at"], case["runner"]["model"]) == (runs, pass_at, "haiku")
        assert ("mapping_runs" in case) is reduced
        assert ("mapping_pass_at" in case) is reduced

    @pytest.mark.parametrize("mode, verdict, reason", [
        ("pass", "pass", None), ("fail", "fail", None), ("err", "not-run", "runs-errored")])
    def test_a_one_run_case_at_a_two_of_three_bar_is_decided_by_its_one_run(self, ws, mode, verdict, reason):
        self._mapping(ws)
        ws.set("mode-c1", mode)
        request_id = ws.started("c1")
        ws.wait(request_id)
        result = ws.case_result(request_id, "c1")
        assert (result["verdict"], result["reason"]) == (verdict, reason)
        doc = json.loads((ws.req(request_id) / "request.json").read_text())["cases"][0]
        assert (doc["mapping_runs"], doc["mapping_pass_at"]) == (3, 2)

    @pytest.mark.parametrize("extra, words", [
        ((), ()), (("--merge-model",), ("--merge-model",)), (("--full-bar",), ("--full-bar",)),
        (("--merge-model", "--full-bar"), ("--merge-model", "--full-bar"))])
    def test_the_host_terminal_command_carries_the_flags_it_was_given(self, ws, monkeypatch, extra, words):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", "/opt/my shim/portage-eval")
        rc, out, _ = ws.main("eval", "start", "--repo", str(ws.repo), "--plugin", "plugins/p", "--case", "c1",
                             *extra)
        assert rc == 3
        line = next(x for x in out.splitlines() if x.startswith("run from a host terminal: "))
        parsed = shlex.split(line.split(": ", 1)[1])
        assert [w for w in parsed if w.startswith("--") and w in ("--merge-model", "--full-bar")] == list(words)


class TestPausedCorpus:
    def _pause(self, ws, doc):
        (ws.repo / "plugins" / "p" / "evals" / "eval-gate.json").write_text(json.dumps(doc))

    def test_start_refuses_every_case_of_a_paused_plugin_and_starts_nothing(self, ws):
        self._pause(ws, {**MAPPING, "paused": True})
        rc, out, err = ws.start("c1", "c2")
        assert rc == 2
        assert "plugins/p" in err and "paused by the operator" in err and "nothing was run" in err
        assert '"paused": true' in err and "evals/eval-gate.json" in err
        assert "request:" not in out
        assert not ws.eval_root.exists() or list(ws.eval_root.iterdir()) == []
        assert ws.count("case-started-c1") == 0 and ws.count("case-started-c2") == 0

    @pytest.mark.parametrize("value", [False, None])
    def test_a_plugin_that_is_not_paused_starts_as_before(self, ws, value):
        self._pause(ws, MAPPING if value is None else {**MAPPING, "paused": value})
        request_id = ws.started("c1")
        assert ws.wait(request_id)[0] == 0

    def test_a_mapping_whose_pause_is_not_a_boolean_is_refused_as_invalid(self, ws):
        self._pause(ws, {**MAPPING, "paused": "true"})
        rc, out, err = ws.start("c1")
        assert rc == 2
        assert "mapping invalid" in err and "paused" in err
        assert "request:" not in out

    def test_a_case_that_lifts_its_plugin_pause_starts_alone_and_its_paused_neighbour_is_refused(self, ws):
        cases = {**MAPPING["cases"], "c1": {**MAPPING["cases"]["c1"], "paused": False}}
        self._pause(ws, {**MAPPING, "paused": True, "cases": cases})
        request_id = ws.started("c1")
        assert ws.wait(request_id)[0] == 0
        rc, out, err = ws.start("c1", "c2")
        assert rc == 2
        assert "'c2'" in err and "paused by the operator" in err and "'c1'" not in err
        assert "request:" not in out
        assert ws.count("case-started-c2") == 0

    def test_a_case_paused_on_its_own_is_refused_in_a_plugin_that_is_not_paused(self, ws):
        cases = {**MAPPING["cases"], "c2": {**MAPPING["cases"]["c2"], "paused": True}}
        self._pause(ws, {**MAPPING, "cases": cases})
        rc, _, err = ws.start("c2")
        assert rc == 2
        assert "'c2'" in err and "paused by the operator" in err
        assert ws.wait(ws.started("c1"))[0] == 0

    def test_pausing_is_per_plugin_so_a_sibling_plugin_still_starts(self, ws):
        sibling = ws.repo / "plugins" / "s"
        (sibling / "skills").mkdir(parents=True)
        (sibling / "skills" / "x.md").write_text("x")
        (sibling / "evals" / "c1").mkdir(parents=True)
        (sibling / "evals" / "c1" / "case.yaml").write_text("name: x\n")
        (sibling / "evals" / "eval-gate.json").write_text(json.dumps(
            {**MAPPING, "cases": {"c1": MAPPING["cases"]["c1"]}}))
        self._pause(ws, {**MAPPING, "paused": True})
        assert ws.start("c1", plugin="plugins/p")[0] == 2
        rc, out, err = ws.start("c1", plugin="plugins/s")
        assert rc == 0, err
        assert "request:" in out


class TestWorker:
    def test_a_failing_canary_reports_every_case_not_run_runner_broken_and_never_starts_a_case(self, ws):
        ws.set("canary-mode", "fail")
        request_id = ws.started("c1", "c2")
        rc, out, _ = ws.wait(request_id)
        assert rc == 3
        for case in ("c1", "c2"):
            r = ws.case_result(request_id, case)
            assert (r["verdict"], r["reason"], r["next_step"]) == (
                "not-run", "runner-broken", "stop and report")
        assert out.count("not run: runner-broken") == 2
        assert out.count("next step: stop and report") == 2
        assert ws.count("case-started-c1") == 0 and ws.count("case-started-c2") == 0

    def test_a_second_request_after_a_failed_canary_runs_the_canary_again(self, ws):
        ws.set("canary-mode", "fail")
        ws.wait(ws.started("c1"))
        assert ws.count("canary-started") == 1
        ws.wait(ws.started("c1"))
        assert ws.count("canary-started") == 2

    def test_the_canary_runs_once_per_request_not_once_per_case(self, ws):
        ws.wait(ws.started("c1", "c2"))
        assert ws.count("canary-started") == 1

    @pytest.mark.parametrize("home_kind", ["under-tmp", "over-51-characters"])
    def test_a_temp_base_under_tmp_or_over_51_characters_is_runner_broken_and_starts_no_runner(
            self, ws, monkeypatch, tmp_path, home_kind):
        if home_kind == "under-tmp":
            odd = Path(tempfile.mkdtemp(dir="/tmp", prefix="pg"))
        else:
            odd = Path.home() / ".cache" / ("x" * 36)
        (odd / ".claude").mkdir(parents=True)
        try:
            monkeypatch.setenv("HOME", str(odd))
            request_id = ws.started("c1")
            ws.home = odd
            rc, out, _ = ws.wait(request_id)
            assert rc == 3 and "not run: runner-broken" in out
            assert ws.count("canary-started") == 0 and ws.count("case-started-c1") == 0
        finally:
            _reap(ws)
            shutil.rmtree(odd, ignore_errors=True)

    def test_the_runner_temp_base_comes_from_home_never_from_xdg_cache_home(self, ws, monkeypatch):
        monkeypatch.setenv("XDG_CACHE_HOME", str(Path("/tmp") / "xdg-cache-should-be-ignored"))
        rc, out, _ = ws.wait(ws.started("c1"))
        assert rc == 0 and "case c1: pass" in out
        assert (ws.home / ".cache" / "pegt").is_dir()

    def test_a_worker_that_raises_still_writes_result_json_as_not_run_runner_broken(self, ws, tmp_path):
        req = tmp_path / "req"
        req.mkdir(mode=0o700)
        (req / "request.json").write_text(json.dumps({
            "schema_version": 1, "id": "local-aaaaaaaaaaaa", "backend": "local",
            "repo": str(ws.repo), "plugin_root": "plugins/p",
            "cases": [{"case": "c1", "runs": 3, "pass_at": 2, "runner": MAPPING["runner"]},
                      {"case": "c2", "runs": 3, "pass_at": 2, "runner": MAPPING["runner"]}]}))

        def explode(runner, cwd, timeout):
            raise RuntimeError("boom")

        local.run_worker(req, env={**os.environ}, execute=explode)
        result = json.loads((req / "result.json").read_text())
        assert [(c["case"], c["verdict"], c["reason"], c["next_step"]) for c in result["cases"]] == [
            ("c1", "not-run", "runner-broken", "stop and report"),
            ("c2", "not-run", "runner-broken", "stop and report")]

    def test_a_worker_that_raises_after_deciding_a_case_keeps_that_case_and_breaks_the_rest(self, ws):
        request_id = ws.started("c1")
        ws.wait(request_id)
        req = ws.req(request_id)
        doc = json.loads((req / "request.json").read_text())
        doc["cases"].append({**doc["cases"][0], "case": "c2"})
        (req / "request.json").write_text(json.dumps(doc))
        for stale in [req / "result.json", *(req / "results").iterdir()]:
            stale.unlink()
        calls = []

        def real_for_the_canary_and_c1_then_explode(runner, cwd, timeout):
            calls.append(1)
            if len(calls) > 2:
                raise RuntimeError("boom")
            return execute(runner, cwd, timeout)

        local.run_worker(req, env={**os.environ}, execute=real_for_the_canary_and_c1_then_explode)
        result = json.loads((req / "result.json").read_text())
        assert [(c["case"], c["verdict"], c["reason"]) for c in result["cases"]] == [
            ("c1", "pass", None), ("c2", "not-run", "runner-broken")]
        assert (req / "results" / "c1.json").exists() and not (req / "results" / "c2.json").exists()


class TestWaitModelAndReducedRuns:
    """wait names each case's model and, for a reduced case, the runs used and the pass bar left untested."""

    def _reduced_mapping(self, ws):
        runner = {"model": "opus", "push_model": "haiku", "allow_tools": ["Read"], "max_cost_usd": 2.0,
                  "build_session_runs": 1}
        case = {"measures": ["skills"], "runs": 3, "pass_at": 2}
        doc = {"schema_version": 1, "runner": runner, "cases": {"c1": case, "c2": case}}
        (ws.repo / "plugins" / "p" / "evals" / "eval-gate.json").write_text(json.dumps(doc))

    @staticmethod
    def _block(out, case):
        return re.search(rf"^case {case}: .*\n(?:  .*\n?)*", out, re.M).group(0)

    def test_a_reduced_passing_case_names_the_push_model_the_runs_used_and_the_pass_bar_not_tested(self, ws):
        self._reduced_mapping(ws)
        rc, out, _ = ws.wait(ws.started("c1"))
        block = self._block(out, "c1")
        assert rc == 0 and block.startswith("case c1: pass\n")
        assert "  model: haiku\n" in block
        assert "  runs: 1 of the mapping's 3\n" in block
        assert "  pass bar not tested: 2 of 3\n" in block

    def test_a_full_bar_case_names_its_model_and_has_no_runs_line(self, ws):
        self._reduced_mapping(ws)
        rc, out, _ = ws.wait(ws.started("c1", extra=("--full-bar",)))
        block = self._block(out, "c1")
        assert rc == 0 and "  model: haiku\n" in block
        assert not re.search(r"^  (runs|pass bar not tested):", block, re.M)

    def test_a_not_run_case_names_its_model(self, ws):
        self._reduced_mapping(ws)
        ws.set("mode-c2", "err")
        rc, out, _ = ws.wait(ws.started("c1", "c2"))
        block = self._block(out, "c2")
        assert rc == 3 and "  model: haiku\n" in block and "not run: runs-errored" in block

    def test_a_request_written_before_the_mapping_fields_renders_its_verdicts_plus_the_model_line(self, ws):
        request_id = ws.started("c1")
        ws.wait(request_id)
        path = ws.req(request_id)
        legacy = {"cases": [{"case": "c1", "runs": 2, "pass_at": 1, "runner": {"model": "opus"}}]}
        (path / "request.json").write_text(json.dumps(legacy))
        run = {"passed": True, "score": 1}
        (path / "result.json").write_text(json.dumps(
            {"cases": [{"case": "c1", "verdict": "pass", "runs": [run, run]}]}))
        rc, out, _ = ws.wait(request_id)
        assert rc == 0
        assert out == (f"request: {request_id}\nsummary: 1 passed\ncase c1: pass\n  model: opus\n"
                       "  run 1: score 1 passed\n  run 2: score 1 passed\n")

    @pytest.mark.parametrize("fields", [
        {"mapping_runs": 3, "mapping_pass_at": True}, {"mapping_runs": "3", "mapping_pass_at": 2},
        {"mapping_runs": 3.0, "mapping_pass_at": 2}, {"mapping_runs": 3, "mapping_pass_at": False},
        {"mapping_runs": 3, "mapping_pass_at": 0}, {"mapping_runs": 3, "mapping_pass_at": 4},
        {"mapping_runs": 3}, {"mapping_runs": None, "mapping_pass_at": None}])
    def test_off_shape_mapping_fields_print_no_runs_lines_and_do_not_crash_the_report(self, ws, fields):
        request_id = ws.started("c1")
        path = ws.req(request_id) / "request.json"
        doc = json.loads(path.read_text())
        doc["cases"][0].update(runs=1, pass_at=1, **fields)
        _replace_atomically(path, doc)
        rc, out, _ = ws.wait(request_id)
        assert rc == 0 and "  model: " in out
        assert not re.search(r"^  (runs|pass bar not tested):", out, re.M)

    def _wait_with_mapping(self, ws, runs, mapping_runs, mapping_pass_at):
        request_id = ws.started("c1")
        path = ws.req(request_id) / "request.json"
        doc = json.loads(path.read_text())
        doc["cases"][0].update(runs=runs, mapping_runs=mapping_runs, mapping_pass_at=mapping_pass_at)
        _replace_atomically(path, doc)
        return ws.wait(request_id)[1]

    def test_a_valid_mapping_pair_does_print_the_runs_lines(self, ws):
        out = self._wait_with_mapping(ws, 1, 5, 5)
        assert "  runs: 1 of the mapping's 5\n" in out
        assert "  pass bar not tested: 5 of 5\n" in out

    def test_the_untested_pass_bar_is_the_mappings_own_pass_at_not_the_runs_left_over(self, ws):
        out = self._wait_with_mapping(ws, 2, 4, 3)
        assert "  runs: 2 of the mapping's 4\n" in out
        assert "  pass bar not tested: 3 of 4\n" in out

    def test_a_case_run_at_the_mappings_full_runs_prints_no_runs_lines(self, ws):
        out = self._wait_with_mapping(ws, 3, 3, 2)
        assert "  model: " in out
        assert not re.search(r"^  (runs|pass bar not tested):", out, re.M)

    @pytest.mark.parametrize("doc, ok", [
        ({"case": "c1", "verdict": "pass", "runs": []}, True),
        ({"case": "c1", "verdict": "fail", "runs": []}, True),
        ({"case": "c1", "verdict": "not-run", "runs": []}, True),
        ({"case": "c1", "verdict": "skipped", "runs": []}, False),
        ({"case": 1, "verdict": "pass", "runs": []}, False),
        ({"verdict": "pass", "runs": []}, False),
        ({"case": "c1", "verdict": "pass", "runs": {}}, False),
        ({"case": "c1", "verdict": "pass"}, False)])
    def test_a_case_result_is_valid_only_with_a_case_name_a_known_verdict_and_a_runs_list(self, doc, ok):
        assert request.valid_case_result(doc) is ok
        assert request.valid_result({"cases": [doc]}) is ok


class TestWait:
    def test_wait_prints_each_cases_verdict_and_each_runs_score_with_a_summary_first(self, ws):
        ws.set("mode-c1", "fail")
        ws.set("mode-c2", "pass")
        request_id = ws.started("c1", "c2")
        rc, out, _ = ws.wait(request_id)
        lines = out.splitlines()
        assert lines[0] == f"request: {request_id}"
        assert lines[1] == "summary: 1 failed, 1 passed"
        assert "case c1: fail" in out and "case c2: pass" in out
        c1 = out.split("case c1: fail")[1].split("case c2")[0]
        c2 = out.split("case c2: pass")[1]
        assert c1.count("score 0.5") == 2 and "run 1: score 0.5 failed" in c1
        assert c2.count("score 1") == 2 and "run 1: score 1 passed" in c2

    def test_wait_reads_a_result_whose_runs_carry_the_timing_fields_and_prints_the_same(self, ws):
        ws.set("mode-c1", "fail")
        request_id = ws.started("c1", "c2")
        assert ws.wait(request_id)[0] == 1
        path = ws.req(request_id) / "result.json"
        timing = ("duration_seconds", "cost_usd", "judge_cost_usd")
        doc = json.loads(path.read_text())
        for c in doc["cases"]:
            for run in c["runs"]:
                assert all(k in run for k in timing)
                for k in timing:
                    del run[k]
        path.write_text(json.dumps(doc))
        plain = ws.wait(request_id)
        for c in doc["cases"]:
            for i, run in enumerate(c["runs"]):
                run.update(duration_seconds=10.5 + i, cost_usd=0.4, judge_cost_usd=None)
        path.write_text(json.dumps(doc))
        assert plain[0] == 1
        assert ws.wait(request_id) == plain

    def test_wait_exits_0_when_every_case_passed(self, ws):
        rc, out, _ = ws.wait(ws.started("c1", "c2"))
        assert rc == 0 and "summary: 2 passed" in out

    def test_wait_exits_1_when_one_case_failed_and_another_was_not_run(self, ws):
        ws.set("mode-c1", "fail")
        ws.set("mode-c2", "err")
        rc, out, _ = ws.wait(ws.started("c1", "c2"))
        assert rc == 1
        assert "summary: 1 failed, 1 not run" in out
        assert "not run: runs-errored" in out and "next step: stop and report" in out

    def test_wait_exits_3_when_nothing_failed_and_a_case_was_not_run(self, ws):
        ws.set("mode-c2", "err")
        rc, out, _ = ws.wait(ws.started("c1", "c2"))
        assert rc == 3
        assert "summary: 1 not run, 1 passed" in out

    def test_wait_exits_4_while_the_stub_is_still_blocked_and_says_how_to_wait_again(self, ws):
        ws.set("hold")
        request_id = ws.started("c1", "c2")
        until(lambda: ws.count("case-started-c1"))
        rc, out, _ = ws.wait(request_id, seconds=1)
        assert rc == 4
        assert f"request: {request_id}" in out
        assert f"wait again: portage eval wait {request_id}" in out
        assert "0 of 2 cases finished" in out

    def test_wait_reports_the_cases_finished_so_far_while_it_still_runs(self, ws):
        ws.set("hold")
        ws.release()
        request_id = ws.started("c1", "c2")
        ws.wait(request_id)
        (ws.req(request_id) / "result.json").unlink()
        (ws.req(request_id) / "results" / "c2.json").unlink()
        with open(ws.req(request_id) / local.LOCK_NAME, "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            rc, out, _ = ws.wait(request_id, seconds=1)
        assert rc == 4 and "1 of 2 cases finished (c1)" in out

    @pytest.mark.parametrize("bad", ["local-nosuchrequest", "local-aaaaaaaaaaaa"])
    def test_wait_on_an_unknown_identifier_exits_2(self, ws, bad):
        rc, out, err = ws.wait(bad)
        assert rc == 2 and err

    def test_wait_with_no_bound_returns_within_110_seconds_of_a_request_that_never_finishes(
            self, ws, monkeypatch):
        ws.set("hold")
        request_id = ws.started("c1")
        until(lambda: ws.count("case-started-c1"))
        now = [1000.0]
        monkeypatch.setattr(local, "CLOCK", lambda: now[0])
        monkeypatch.setattr(local, "SLEEP", lambda s: now.__setitem__(0, now[0] + s))
        rc, out, _ = ws.main("eval", "wait", request_id)
        assert rc == 4
        assert 100 <= now[0] - 1000.0 <= 110

    @pytest.mark.parametrize("seconds", ["541", "0", "-5"])
    def test_a_timeout_outside_1_to_540_is_refused(self, ws, seconds):
        request_id = ws.started("c1")
        rc, out, err = ws.main("eval", "wait", request_id, "--timeout-seconds", seconds)
        assert rc == 2 and "540" in err

    def test_the_bounds_540_and_1_are_accepted(self, ws):
        request_id = ws.started("c1")
        ws.wait(request_id, seconds=60)
        assert ws.main("eval", "wait", request_id, "--timeout-seconds", "540")[0] == 0
        assert ws.main("eval", "wait", request_id, "--timeout-seconds", "1")[0] == 0

    def test_wait_fed_a_truncated_result_json_reports_no_verdict_from_it(self, ws):
        ws.set("hold")
        request_id = ws.started("c1")
        until(lambda: ws.count("case-started-c1"))
        good = json.dumps({"schema_version": 1, "cases": [
            {"case": "c1", "verdict": "pass", "reason": None, "passed": 2, "failed": 0,
             "errored": 0, "next_step": None, "runs": []}]})
        (ws.req(request_id) / "result.json").write_text(good[: len(good) // 2])
        rc, out, _ = ws.wait(request_id, seconds=1)
        assert rc == 4
        assert "pass" not in out

    def test_a_truncated_result_json_from_a_dead_worker_is_interrupted_not_a_verdict(self, ws):
        ws.set("hold")
        request_id = ws.started("c1")
        until(lambda: ws.count("case-started-c1"))
        os.kill(ws.worker_pid(request_id), signal.SIGKILL)
        (ws.req(request_id) / "result.json").write_text('{"schema_version": 1, "cases": [{"ca')
        rc, out, _ = ws.wait(request_id, seconds=10)
        assert rc == 3 and "not run: interrupted" in out

    def test_a_result_json_of_the_wrong_shape_is_not_a_verdict(self, ws):
        ws.set("hold")
        request_id = ws.started("c1")
        until(lambda: ws.count("case-started-c1"))
        (ws.req(request_id) / "result.json").write_text(json.dumps({"cases": [{"case": "c1", "verdict": "banana"}]}))
        rc, out, _ = ws.wait(request_id, seconds=1)
        assert rc == 4 and "banana" not in out

    @pytest.mark.parametrize("bad", [
        "../../x", "local-ABCDEFGHIJKL", "local-abc", "/etc/passwd", "local-abcdefghijkl/../x",
        "local-abcdefghijkl\n", "x-abcdefghijkl", ""])
    def test_off_shape_identifiers_exit_2_and_read_nothing(self, ws, bad):
        decoy = ws.home / ".local" / "state" / "x"
        decoy.mkdir(parents=True)
        ws.eval_root.mkdir(parents=True)
        leaked = {"case": "leak", "verdict": "pass", "reason": None, "passed": 1, "failed": 0,
                  "errored": 0, "next_step": None, "runs": []}
        (decoy / "request.json").write_text(json.dumps({"cases": [{"case": "leak", "runs": 1}]}))
        (decoy / "result.json").write_text(json.dumps({"cases": [leaked]}))
        before = sorted(p.name for p in (ws.home / ".local" / "state").iterdir())
        rc, out, err = ws.main("eval", "wait", bad)
        assert rc == 2 and "leak" not in out + err
        assert sorted(p.name for p in (ws.home / ".local" / "state").iterdir()) == before

    def test_an_off_shape_identifier_creates_nothing_even_in_a_home_with_no_state_directory(self, ws):
        rc, _, _ = ws.main("eval", "wait", "../../x")
        assert rc == 2
        assert not (ws.home / ".local").exists()


class TestInterruptedWorker:
    def test_a_killed_worker_leaves_its_unfinished_cases_not_run_interrupted_with_exit_3_never_4(self, ws):
        ws.set("hold")
        request_id = ws.started("c1", "c2")
        until(lambda: ws.count("case-started-c1"))
        os.kill(ws.worker_pid(request_id), signal.SIGKILL)
        rc, out, _ = ws.wait(request_id, seconds=30)
        assert rc == 3
        assert out.count("not run: interrupted") == 2
        assert out.count("next step: resubmit") == 2
        assert "summary: 2 not run" in out

    def test_a_dead_worker_whose_pid_is_now_a_live_unrelated_process_is_interrupted_not_running(self, ws):
        ws.set("hold")
        request_id = ws.started("c1")
        until(lambda: ws.count("case-started-c1"))
        os.kill(ws.worker_pid(request_id), signal.SIGKILL)
        (ws.req(request_id) / "worker.pid").write_text(f"{os.getpid()}\n")
        rc, out, _ = ws.wait(request_id, seconds=10)
        assert rc == 3
        assert "not run: interrupted" in out

    def test_a_killed_worker_keeps_the_cases_that_finished_before_it_died(self, ws):
        request_id = ws.started("c1")
        ws.wait(request_id)
        req = ws.req(request_id)
        doc = json.loads((req / "request.json").read_text())
        doc["cases"].append({**doc["cases"][0], "case": "c2"})
        (req / "request.json").write_text(json.dumps(doc))
        (req / "result.json").unlink()
        ws.set("hold")
        child = shutil_which_dead_pid()
        (req / "worker.pid").write_text(str(child))
        rc, out, _ = ws.wait(request_id, seconds=10)
        assert rc == 3
        assert "case c1: pass" in out and "case c2: not run" in out and "not run: interrupted" in out

    def test_sigterm_stops_the_runner_process_group_and_the_cases_are_not_run_interrupted(self, ws):
        ws.set("hold")
        request_id = ws.started("c1")
        until(lambda: ws.count("case-started-c1") and (ws.ctl / "child.pid").exists())
        runner_pid = ws.started_pids("c1")[0]
        child_pid = int((ws.ctl / "child.pid").read_text())
        os.kill(ws.worker_pid(request_id), signal.SIGTERM)
        until(lambda: not _alive(runner_pid) and not _alive(child_pid))
        rc, out, _ = ws.wait(request_id, seconds=30)
        assert rc == 3 and "not run: interrupted" in out


def shutil_which_dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class TestRequestInterface:
    def test_the_not_run_block_is_one_function_start_and_wait_both_print(self, ws, capsys):
        request.print_not_run_block("runner-broken")
        out = capsys.readouterr().out
        assert out == "not run: runner-broken\nnext step: stop and report\n"
        request.print_not_run_block("interrupted", indent="  ")
        assert capsys.readouterr().out == "  not run: interrupted\n  next step: resubmit\n"


SHIM = "/home/someone/.local/state/trailhead/bin/portage-eval"


def _mountinfo(ws, monkeypatch, *masked):
    outpost = ws.acct / ".local" / "state" / "outpost"
    lines = [f"{i} 1 0:{i} / {outpost / name} rw,nosuid - tmpfs tmpfs rw" for i, name in enumerate(masked, 40)]
    path = ws.acct / "mountinfo"
    path.write_text("\n".join(["1 0 8:1 / / rw - xfs /dev/sda1 rw", *lines]) + "\n")
    monkeypatch.setattr(gate_sandbox, "MOUNTINFO", path)


def _in_sandbox(ws, monkeypatch):
    _mountinfo(ws, monkeypatch, "operator", "registration", "sessions", "db")


def _outside_sandbox(ws, monkeypatch):
    _mountinfo(ws, monkeypatch)


class TestBackendChoice:
    def test_a_sandbox_the_detector_sees_stops_start_and_tells_the_operator_to_use_a_host_terminal(
            self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", SHIM)
        rc, out, _ = ws.main(*self._argv(ws))
        assert rc == 3
        assert "not run: could-not-leave-sandbox" in out.splitlines()
        assert "host terminal" in out
        assert f"{SHIM} start --plugin plugins/p --case c1 --case c2 --repo {ws.repo}" in out
        assert "chezmoi apply" not in out and "outside the sandbox" not in out
        assert ws.count("canary-started") == 0

    def test_the_sandbox_marker_variable_alone_does_not_stop_start(self, ws, monkeypatch):
        _outside_sandbox(ws, monkeypatch)
        monkeypatch.setenv("SANDBOX_RUNTIME", "1")
        rc, out, err = ws.main(*self._argv(ws))
        assert rc == 0, (out, err)
        assert "request:" in out

    def test_without_the_marker_a_sandbox_the_detector_sees_still_stops_start(self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)
        rc, out, _ = ws.main(*self._argv(ws))
        assert rc == 3
        assert "not run: could-not-leave-sandbox" in out.splitlines()

    def _argv(self, ws, *extra):
        return ["eval", "start", "--repo", str(ws.repo), "--plugin", "plugins/p", "--case", "c1",
                "--case", "c2", *extra]

    def test_the_sandbox_marker_with_no_backend_is_not_run_could_not_leave_sandbox_and_starts_nothing(
            self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        rc, out, err = ws.main(*self._argv(ws))
        assert rc == 3, (out, err)
        assert "not run: could-not-leave-sandbox" in out.splitlines()
        assert "request:" not in out
        assert not ws.eval_root.exists() or list(ws.eval_root.iterdir()) == []
        assert ws.count("canary-started") == 0

    def test_without_the_marker_and_with_no_backend_the_request_runs_on_the_local_backend(self, ws):
        rc, out, err = ws.main(*self._argv(ws))
        assert rc == 0, (out, err)
        request_id = re.search(r"^request: (\S+)$", out, re.M).group(1)
        assert json.loads((ws.req(request_id) / "request.json").read_text())["backend"] == "local"
        rc, out, _ = ws.wait(request_id)
        assert rc == 0 and "case c1: pass" in out

    def test_an_explicit_local_backend_runs_even_with_the_sandbox_marker(self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        request_id = ws.started("c1")
        rc, out, _ = ws.wait(request_id)
        assert rc == 0 and "case c1: pass" in out

    def test_through_the_shim_the_message_names_the_cause_and_the_expanded_shim_command(self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", SHIM)
        rc, out, _ = ws.main(*self._argv(ws))
        assert rc == 3
        assert "next step: stop and report" in out.splitlines()
        assert f"{SHIM} start --plugin plugins/p --case c1 --case c2 --repo {ws.repo}" in out

    def test_not_through_the_shim_with_the_default_shim_installed_prints_the_paste_ready_command(
            self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.delenv("PORTAGE_EVAL_SHIM", raising=False)
        default = ws.home / ".local" / "state" / "trailhead" / "bin" / "portage-eval"
        default.parent.mkdir(parents=True)
        default.write_text("#!/bin/sh\nexit 0\n")
        default.chmod(0o755)
        rc, out, _ = ws.main(*self._argv(ws))
        assert rc == 3
        expected = f"run from a host terminal: {default} start --plugin plugins/p --case c1 --case c2 --repo {ws.repo}"
        assert expected in out
        assert "not installed" not in out

    def test_not_through_the_shim_with_no_default_shim_says_it_is_not_installed_and_names_no_command(
            self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.delenv("PORTAGE_EVAL_SHIM", raising=False)
        missing = ws.home / ".local" / "state" / "trailhead" / "bin" / "portage-eval"
        assert not missing.exists()
        rc, out, _ = ws.main(*self._argv(ws))
        assert rc == 3
        assert "not run: could-not-leave-sandbox" in out.splitlines()
        assert "next step: stop and report" in out.splitlines()
        assert "not installed" in out and "trailhead update" in out
        assert "claude" in out and "host terminal" in out
        assert "run from a host terminal:" not in out
        assert str(missing) not in out

    def test_a_default_shim_that_is_not_an_executable_file_is_treated_as_not_installed(
            self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.delenv("PORTAGE_EVAL_SHIM", raising=False)
        default = ws.home / ".local" / "state" / "trailhead" / "bin" / "portage-eval"
        default.parent.mkdir(parents=True)
        default.write_text("#!/bin/sh\nexit 0\n")
        default.chmod(0o644)
        _, out, _ = ws.main(*self._argv(ws))
        assert "not installed" in out and "run from a host terminal:" not in out

    def test_a_shim_path_with_a_space_is_quoted_in_the_command_to_paste(self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", "/home/a b/bin/portage-eval")
        _, out, _ = ws.main(*self._argv(ws))
        assert "'/home/a b/bin/portage-eval' start --plugin plugins/p" in out

    @pytest.mark.parametrize("bad", ["portage-eval", "relative/portage-eval", "/x/y\nz", ""])
    def test_a_shim_path_that_is_not_absolute_or_has_a_control_character_is_not_named(
            self, ws, monkeypatch, bad):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", bad)
        rc, out, _ = ws.main(*self._argv(ws))
        assert rc == 3
        assert "cause:" not in out
        assert not re.search(rf"(^|\s){re.escape(bad)} start", out)

    def test_the_wait_command_names_the_absolute_shim_when_run_through_it(self, ws, monkeypatch):
        ws.set("hold")
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", SHIM)
        request_id = ws.started("c1")
        rc, out, _ = ws.main("eval", "start", "--repo", str(ws.repo), "--plugin", "plugins/p",
                             "--case", "c2", "--backend", "local")
        second = re.search(r"^request: (\S+)$", out, re.M).group(1)
        assert f"wait: {SHIM} wait {second}" in out.splitlines()
        rc, out, _ = ws.wait(request_id, seconds=1)
        assert rc == 4 and f"wait again: {SHIM} wait {request_id}" in out
        ws.release()

    def test_a_runner_that_has_moved_since_the_shim_was_built_is_runner_broken_stop_and_report_with_the_update_cause(
            self, ws, monkeypatch, tmp_path):
        monkeypatch.setenv("PORTAGE_EVAL_RUNNER", str(tmp_path / "gone" / "claude"))
        request_id = ws.started("c1")
        rc, out, _ = ws.wait(request_id)
        assert rc == 3
        lines = out.splitlines()
        assert "  not run: runner-broken" in lines and "  next step: stop and report" in lines
        assert any(line.startswith("  cause:") and "trailhead update" in line for line in lines)
        assert "next step: run trailhead update" not in out
        assert ws.count("canary-started") == 0
        recorded = json.loads((ws.req(request_id) / "results" / "c1.json").read_text())
        assert recorded["next_step"] == "stop and report"

    def test_a_failing_canary_still_says_stop_and_report(self, ws):
        ws.set("canary-mode", "fail")
        request_id = ws.started("c1")
        rc, out, _ = ws.wait(request_id)
        assert rc == 3 and "next step: stop and report" in out


class TestRequireVersion:
    def _argv(self, ws, version, *extra):
        return ["eval", "start", "--repo", str(ws.repo), "--plugin", "plugins/p", "--case", "c1",
                "--require-version", version, *extra]

    def _nothing_created(self, ws):
        assert not ws.eval_root.exists() or list(ws.eval_root.iterdir()) == []
        assert ws.count("canary-started") == 0

    def test_a_required_version_above_this_commands_is_not_run_too_old_and_creates_nothing(self, ws):
        have = request.EVAL_COMMAND_VERSION
        rc, out, err = ws.main(*self._argv(ws, str(have + 1), "--backend", "local"))
        assert rc == 3, (out, err)
        lines = out.splitlines()
        assert "not run: eval-command-too-old" in lines
        assert "next step: stop and report" in lines
        assert f"required version: {have + 1}" in lines
        assert f"this command's version: {have}" in lines
        assert "trailhead update" in out and "new session" in out
        assert "request:" not in out
        self._nothing_created(ws)

    @pytest.mark.parametrize("delta", [0, -1, -2])
    def test_a_required_version_at_or_below_this_commands_starts_the_request(self, ws, delta):
        required = max(request.EVAL_COMMAND_VERSION + delta, 0)
        rc, out, err = ws.main(*self._argv(ws, str(required), "--backend", "local"))
        assert rc == 0, (out, err)
        request_id = re.search(r"^request: (\S+)$", out, re.M).group(1)
        rc, out, _ = ws.wait(request_id)
        assert rc == 0 and "case c1: pass" in out

    @pytest.mark.parametrize("value", ["abc", "-1", "2.0", "+2", " 2", "2 ", "2\n", "", "1" * 30,
                                       "\u0662", "\u0661\u0662", "\uff12", "0x2"])
    def test_a_value_that_is_not_plain_ascii_digits_is_refused_naming_it_and_creates_nothing(self, ws, value):
        rc, out, err = ws.main(*self._argv(ws, value, "--backend", "local"))
        assert rc == 2, (out, err)
        assert repr(value) in err and "request:" not in out
        self._nothing_created(ws)

    def test_with_the_sandbox_marker_a_too_high_version_is_too_old_not_could_not_leave_sandbox(
            self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        rc, out, err = ws.main(*self._argv(ws, str(request.EVAL_COMMAND_VERSION + 1)))
        assert rc == 3, (out, err)
        assert "not run: eval-command-too-old" in out.splitlines()
        assert "could-not-leave-sandbox" not in out
        self._nothing_created(ws)

    def test_with_the_sandbox_marker_a_satisfied_version_is_still_could_not_leave_sandbox(self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        rc, out, _ = ws.main(*self._argv(ws, str(request.EVAL_COMMAND_VERSION)))
        assert rc == 3
        assert "not run: could-not-leave-sandbox" in out.splitlines()

    @pytest.mark.parametrize("version", ["1", "2", "001"])
    def test_the_printed_outside_the_sandbox_command_carries_the_required_version(self, ws, monkeypatch, version):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", SHIM)
        rc, out, _ = ws.main(*self._argv(ws, version, "--case", "c2"))
        assert rc == 3
        assert (f"run from a host terminal: {SHIM} start --require-version {int(version)} --plugin plugins/p "
                f"--case c1 --case c2 --repo {ws.repo}") in out.splitlines()

    def test_the_printed_outside_the_sandbox_command_has_no_version_flag_when_none_was_given(self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", SHIM)
        rc, out, _ = ws.main("eval", "start", "--repo", str(ws.repo), "--plugin", "plugins/p", "--case", "c1")
        assert rc == 3
        printed = [line for line in out.splitlines() if line.startswith("run from a host terminal:")]
        assert printed == [f"run from a host terminal: {SHIM} start --plugin plugins/p --case c1 --repo {ws.repo}"]


class TestNextStepFor:
    @pytest.mark.parametrize("reason", request.STOP_AND_REPORT_REASONS)
    def test_every_stop_and_report_reason_is_followed_by_stop_and_report(self, reason):
        assert request.next_step_for(reason) == request.STOP_AND_REPORT

    @pytest.mark.parametrize("reason", [request.INTERRUPTED, "timeout"])
    def test_interrupted_and_timeout_are_followed_by_resubmit(self, reason):
        assert request.next_step_for(reason) == request.RESUBMIT

    def test_a_reason_nobody_classified_is_followed_by_stop_and_report(self):
        assert request.next_step_for("some-future-reason") == request.STOP_AND_REPORT

    def test_every_not_run_reason_the_modules_define_is_classified_exactly_once(self):
        from portage.eval_core import run as core_run
        slug = re.compile(r"^[a-z]+(-[a-z]+)*\Z")
        not_reasons = {"STOP_AND_REPORT", "RESUBMIT", "SHIM_NAME"}
        defined = {v for mod in (core_run, request) for k, v in vars(mod).items()
                   if k.isupper() and k not in not_reasons and isinstance(v, str) and slug.match(v)}
        assert request.INTERRUPTED in defined and core_run.TIMEOUT in defined
        for reason in sorted(defined):
            count = (request.STOP_AND_REPORT_REASONS.count(reason)
                     + request.RESUBMIT_REASONS.count(reason))
            assert count == 1, (reason, count)


class TestPinnedShimEndToEnd:
    def _shim(self, ws, tmp_path, runner=None):
        from trailhead.install import build_cli_shims, resolve_cli_tools
        from trailhead.pathint import resolve_shim_dir

        stubbin = tmp_path / "stubbin"
        stubbin.mkdir()
        (stubbin / "claude").symlink_to(ws.stub if runner is None else runner)
        env = {"HOME": str(ws.home), "PATH": f"{stubbin}:/usr/bin:/bin"}
        build_cli_shims(resolve_cli_tools({"portage": True}), env=env)
        return resolve_shim_dir(env=env) / "portage-eval"

    def _run(self, shim, ws, *argv, marker=False):
        env = {"HOME": str(ws.home), "PATH": "/usr/bin:/bin"}
        if marker:
            env["SANDBOX_RUNTIME"] = "1"
        return subprocess.run([str(shim), *argv], capture_output=True, text=True, env=env, timeout=120)

    def test_the_shim_starts_a_request_and_waits_for_its_verdict_with_the_stub_runner(self, ws, tmp_path):
        shim = self._shim(ws, tmp_path)
        started = self._run(shim, ws, "start", "--repo", str(ws.repo), "--plugin", "plugins/p",
                            "--case", "c1", "--backend", "local")
        assert started.returncode == 0, started.stderr
        request_id = re.search(r"^request: (\S+)$", started.stdout, re.M).group(1)
        assert f"wait: {shim} wait {request_id}" in started.stdout.splitlines()
        waited = self._run(shim, ws, "wait", request_id, "--timeout-seconds", "100")
        assert waited.returncode == 0, (waited.stdout, waited.stderr)
        assert "case c1: pass" in waited.stdout
        assert ws.count("case-started-c1") == 1

    def test_the_shim_runs_an_uncommitted_edit_of_the_measured_prose_not_the_committed_one(self, ws, tmp_path):
        _commit_repo(ws.repo)
        (ws.repo / "plugins" / "p" / "skills" / "x.md").write_text("edited after the commit")
        shim = self._shim(ws, tmp_path, runner=_recording_runner(ws, tmp_path))
        started = self._run(shim, ws, "start", "--repo", str(ws.repo), "--plugin", "plugins/p",
                            "--case", "c1", "--backend", "local")
        assert started.returncode == 0, started.stderr
        request_id = re.search(r"^request: (\S+)$", started.stdout, re.M).group(1)
        waited = self._run(shim, ws, "wait", request_id, "--timeout-seconds", "100")
        assert waited.returncode == 0, (waited.stdout, waited.stderr)
        assert _recorded(ws, "c1")["files"]["skills/x.md"] == "edited after the commit"

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 folder")
    def test_a_credential_folder_the_sandbox_refuses_and_no_backend_tells_the_session_to_stop(
            self, ws, monkeypatch):
        monkeypatch.setenv("PORTAGE_EVAL_SHIM", SHIM)
        denied = ws.acct / ".local" / "state" / "outpost" / "sessions"
        denied.mkdir(parents=True)
        denied.chmod(0)
        try:
            rc, out, _ = ws.main("eval", "start", "--repo", str(ws.repo), "--plugin", "plugins/p", "--case", "c1")
        finally:
            denied.chmod(0o700)
        assert rc == 3, out
        assert "not run: could-not-leave-sandbox" in out.splitlines()
        assert f"{SHIM} start --plugin plugins/p --case c1 --repo {ws.repo}" in out
        assert "host terminal" in out
        assert not ws.eval_root.exists() or list(ws.eval_root.iterdir()) == []

    def test_the_shim_with_a_too_high_required_version_reports_too_old(self, ws, tmp_path):
        shim = self._shim(ws, tmp_path)
        proc = self._run(shim, ws, "start", "--repo", str(ws.repo), "--plugin", "plugins/p", "--case", "c1",
                         "--require-version", str(request.EVAL_COMMAND_VERSION + 1))
        assert proc.returncode == 3, (proc.stdout, proc.stderr)
        assert "not run: eval-command-too-old" in proc.stdout.splitlines()
        assert not ws.eval_root.exists() or list(ws.eval_root.iterdir()) == []

    def test_without_the_marker_start_runs_locally_with_no_backend_flag(self, ws):
        rc, out, err = ws.main("eval", "start", "--repo", str(ws.repo), "--plugin", "plugins/p", "--case", "c1")
        assert rc == 0, (out, err)
        request_id = re.search(r"^request: (\S+)$", out, re.M).group(1)
        assert ws.main("eval", "wait", request_id, "--timeout-seconds", "100")[0] == 0

    def test_a_runner_moved_after_the_build_surfaces_as_runner_broken_stop_and_report_naming_trailhead_update(
            self, ws, tmp_path):
        shim = self._shim(ws, tmp_path)
        moved = tmp_path / "moved"
        ws.stub.rename(moved)
        started = self._run(shim, ws, "start", "--repo", str(ws.repo), "--plugin", "plugins/p",
                            "--case", "c1", "--backend", "local")
        request_id = re.search(r"^request: (\S+)$", started.stdout, re.M).group(1)
        waited = self._run(shim, ws, "wait", request_id, "--timeout-seconds", "100")
        assert waited.returncode == 3, (waited.stdout, waited.stderr)
        assert "not run: runner-broken" in waited.stdout
        assert "next step: stop and report" in waited.stdout
        assert "cause:" in waited.stdout and "trailhead update" in waited.stdout


class TestTimedOutCase:
    def test_a_case_that_runs_past_the_case_timeout_is_reported_not_run_timeout_next_step_resubmit(
            self, ws, monkeypatch):
        monkeypatch.setattr(local, "CASE_TIMEOUT_SECONDS", 1)
        ws.set("hold")
        request_id, path = request.create_request({
            "repo": str(ws.repo), "plugin_root": "plugins/p",
            "cases": [{"case": "c1", "runs": 1, "pass_at": 1, "runner": MAPPING["runner"]}]})
        local.run_worker(path, env={**os.environ})
        recorded = json.loads((path / "results" / "c1.json").read_text())
        assert (recorded["reason"], recorded["next_step"]) == ("timeout", "resubmit")
        rc, out, _ = ws.wait(request_id, seconds=5)
        assert rc == 3
        assert "not run: timeout" in out and "next step: resubmit" in out


class TestWorkerFinishingDuringWait:
    def test_a_result_written_between_the_liveness_checks_is_reported_not_interrupted(self, ws, monkeypatch):
        request_id, path = request.create_request({
            "repo": str(ws.repo), "plugin_root": "plugins/p",
            "cases": [{"case": "c1", "runs": 1, "pass_at": 1, "runner": MAPPING["runner"]}]})
        calls = []

        def alive(request_path):
            calls.append(request_path)
            if len(calls) == 1:
                return True
            request.write_json(path / "result.json", {"schema_version": 1, "cases": [
                local._write_case(path / "results", request.not_run_case("c1", 1, "runs-errored"))]})
            return False

        (path / "results").mkdir()
        monkeypatch.setattr(local, "_worker_alive", alive)
        monkeypatch.setattr(local, "POLL_SECONDS", 0.01)
        rc, out, _ = ws.wait(request_id, seconds=5)
        assert rc == 3
        assert "not run: runs-errored" in out and "interrupted" not in out


class TestLocalBackendFromInsideTheSandbox:
    def _killed(self, ws):
        ws.set("hold")
        request_id = ws.started("c1", "c2")
        until(lambda: ws.count("case-started-c1"))
        os.kill(ws.worker_pid(request_id), signal.SIGKILL)
        return request_id

    def test_a_request_started_where_the_detector_sees_a_sandbox_whose_worker_is_gone_is_could_not_leave_sandbox(
            self, ws, monkeypatch):
        _in_sandbox(ws, monkeypatch)
        monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)
        request_id = self._killed(ws)
        rc, out, _ = ws.wait(request_id, seconds=30)
        assert rc == 3
        assert out.count("not run: could-not-leave-sandbox") == 2
        assert out.count("next step: stop and report") == 2
        assert "interrupted" not in out and "resubmit" not in out

    def test_a_request_started_where_the_detector_sees_no_sandbox_whose_worker_is_gone_is_interrupted_even_with_the_marker(  # noqa: E501
        self, ws, monkeypatch
    ):
        _outside_sandbox(ws, monkeypatch)
        monkeypatch.setenv("SANDBOX_RUNTIME", "1")
        request_id = self._killed(ws)
        rc, out, _ = ws.wait(request_id, seconds=30)
        assert rc == 3
        assert out.count("not run: interrupted") == 2 and "could-not-leave-sandbox" not in out


class TestTerminatedWorker:
    @pytest.mark.parametrize("in_sandbox, reason, next_step", [
        (True, "could-not-leave-sandbox", "stop and report"),
        (False, "interrupted", "resubmit")])
    def test_a_terminated_worker_marks_its_unfinished_cases_by_where_the_request_was_started(
            self, ws, in_sandbox, reason, next_step):
        _, path = request.create_request({
            "repo": str(ws.repo), "plugin_root": "plugins/p", "started_in_sandbox": in_sandbox,
            "cases": [{"case": c, "runs": 1, "pass_at": 1, "runner": MAPPING["runner"]}
                      for c in ("c1", "c2")]})

        def terminated(runner, cwd, timeout):
            raise local.Terminated()

        local.run_worker(path, env={**os.environ}, execute=terminated)
        result = json.loads((path / "result.json").read_text())
        assert [(c["case"], c["verdict"], c["reason"], c["next_step"]) for c in result["cases"]] == [
            ("c1", "not-run", reason, next_step), ("c2", "not-run", reason, next_step)]


class TestStartKeepsItsWorkerAccounted:
    def test_a_worker_pid_that_cannot_be_written_does_not_turn_a_running_worker_into_a_failed_start(
            self, ws, monkeypatch):
        real = request.create_request

        def with_unwritable_pid(doc):
            request_id, path = real(doc)
            (path / "worker.pid").mkdir()
            return request_id, path

        monkeypatch.setattr(local.req, "create_request", with_unwritable_pid)
        rc, out, err = ws.start("c1")
        assert rc == 0, (out, err)
        request_id = re.search(r"^request: (\S+)$", out, re.M).group(1)
        rc, out, _ = ws.wait(request_id)
        assert rc == 0 and "case c1: pass" in out


class TestWorkerImportIsolation:
    def test_a_request_started_from_a_directory_holding_decoy_modules_never_imports_them(
            self, ws, tmp_path, monkeypatch):
        decoy = tmp_path / "decoy-cwd"
        marker = tmp_path / "imported-from-cwd"
        for package in ("trailhead", "portage"):
            (decoy / package).mkdir(parents=True)
            (decoy / package / "__init__.py").write_text(f"open({str(marker)!r}, 'a').write({package!r})\n")
        (decoy / "json.py").write_text(f"open({str(marker)!r}, 'a').write('json')\n")
        monkeypatch.chdir(decoy)
        monkeypatch.setenv("PYTHONPATH", str(decoy))
        request_id = ws.started("c1")
        rc, out, _ = ws.wait(request_id)
        assert rc == 0 and "case c1: pass" in out
        assert not marker.exists()


GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _git(repo, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
         *args], cwd=repo, check=True, capture_output=True, text=True,
        env={**os.environ, **GIT_ENV}).stdout


def _commit_repo(repo):
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "committed")


def _recording_runner(ws, tmp_path):
    """A runner that writes the plugin directory it was handed (every file's content) and its argv to
    the control directory, one file per case, then behaves as the ordinary stub."""
    script = tmp_path / "recording-runner"
    script.write_text(f"""#!{sys.executable}
import json, os, sys
argv = sys.argv
if "--eval-dir" not in argv:
    case = argv[argv.index("--case") + 1]
    plugin = argv[argv.index("plugin") + 2]
    files = {{}}
    for root, _, names in os.walk(plugin):
        for n in names:
            path = os.path.join(root, n)
            files[os.path.relpath(path, plugin)] = open(path).read()
    json.dump({{"argv": argv, "files": files}}, open(os.path.join({str(ws.ctl)!r}, "rec-" + case + ".json"), "w"))
os.execv({str(ws.stub)!r}, argv)
""")
    script.chmod(0o755)
    return script


def _recorded(ws, case):
    return json.loads(until(lambda: (ws.ctl / f"rec-{case}.json").exists() and (ws.ctl / f"rec-{case}.json"))
                      .read_text())


class TestDirtyWorkingTree:
    @pytest.fixture
    def rec(self, ws, tmp_path, monkeypatch):
        monkeypatch.setenv("PORTAGE_EVAL_RUNNER", str(_recording_runner(ws, tmp_path)))
        _commit_repo(ws.repo)
        return ws

    @pytest.mark.parametrize("edit, relpath, content", [
        (False, "skills/x.md", "x"),
        (True, "skills/x.md", "prose edited after the commit"),
        (True, "skills/x.md", ""),
        (True, "evals/c1/case.yaml", ""),
        (True, "evals/c1/case.yaml", "name: [unclosed\n"),
    ], ids=["clean", "edited-prose", "truncated-prose", "truncated-case", "garbled-case"])
    def test_the_runner_is_handed_the_working_tree_as_it_stands_and_start_never_refuses_it(
            self, rec, edit, relpath, content):
        if edit:
            (rec.repo / "plugins" / "p" / relpath).write_text(content)
        assert bool(_git(rec.repo, "status", "--porcelain").strip()) is edit
        request_id = rec.started("c1")
        assert rec.wait(request_id)[0] == 0
        assert _recorded(rec, "c1")["files"][relpath] == content

    def test_a_request_runs_the_mapping_of_the_working_tree_not_the_committed_one(self, rec):
        edited = {**MAPPING, "runner": {"model": "opus", "allow_tools": ["Read", "Grep"], "max_cost_usd": 3.0}}
        (rec.repo / "plugins" / "p" / "evals" / "eval-gate.json").write_text(json.dumps(edited))
        request_id = rec.started("c1")
        assert rec.wait(request_id)[0] == 0
        doc = json.loads((rec.req(request_id) / "request.json").read_text())
        assert doc["cases"][0]["runner"] == edited["runner"]
        argv = _recorded(rec, "c1")["argv"]
        assert argv[argv.index("--model") + 1] == "opus"
        grants = argv[argv.index("--allow-tools") + 1:]
        assert grants[:2] == ["Read", "Grep"] and grants[2].startswith("-")

    def test_a_request_with_an_unedited_mapping_carries_the_committed_grants(self, rec):
        request_id = rec.started("c1")
        assert rec.wait(request_id)[0] == 0
        argv = _recorded(rec, "c1")["argv"]
        assert argv[argv.index("--model") + 1] == "sonnet"
        grants = argv[argv.index("--allow-tools") + 1:]
        assert grants[0] == "Read" and grants[1].startswith("-")
