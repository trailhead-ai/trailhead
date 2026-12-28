"""Tests for launch/workspace_processes.py — the process table `camp rm` reads
and the signals it sends.

Test contract:
- The table reports a real process's pid, parent, owner, command name,
  argv and working directory, read from `/proc` on Linux and from `ps` +
  `lsof` on darwin.
- A process table camp cannot read raises `ProcessTableUnreadable`, never an
  empty table.
- A process is rooted in a workspace when its cwd, or any argv token, is at or
  under the workspace; a process elsewhere is not.
- Victims exclude other users' processes, the calling process, every ancestor
  of the caller, and tmux servers (which host other workspaces' sessions).
- `kill_processes` ends a process with SIGTERM, escalates to SIGKILL for one
  that ignores it after the grace, and never signals a pid whose start time no
  longer matches the one recorded (a reused pid).
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ._helpers import copy_executable

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))


@pytest.fixture()
def spawned():
    procs: list[subprocess.Popen] = []

    def spawn(argv, **kwargs):
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, **kwargs)
        procs.append(p)
        return p

    yield spawn
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.wait()
        p.stdout.close()
        p.stdin.close()


# A multi-call coreutils (uutils) picks its applet from argv[0] and will not run as a
# copy of `sleep` under another name, so the idle stand-in is a copy of `sh` blocked
# reading a pipe nobody writes.
_IDLE = ("-c", "read _")


def _named_sleep(tmp_path: Path, name: str) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    target = bin_dir / name
    if not target.exists():
        copy_executable(shutil.which("sh"), target)
    return target


def _entry(table, pid):
    return next((p for p in table if p.pid == pid), None)


def _ignores_term(spawned, cwd: Path):
    p = spawned(
        [
            sys.executable,
            "-c",
            "import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);"
            "print('ready',flush=True);time.sleep(300)",
        ],
        cwd=cwd,
    )
    assert p.stdout.readline().strip() == b"ready"
    return p


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="reads /proc")
class TestReadTableFromProc:
    def test_reports_a_real_process_with_its_cwd_argv_and_command_name(self, tmp_path, spawned):
        from camp.launch.workspace_processes import read_table

        claude = _named_sleep(tmp_path, "claude")
        child = spawned([str(claude), *_IDLE], cwd=tmp_path)

        proc = _entry(read_table(), child.pid)

        assert proc is not None
        assert proc.cwd == tmp_path
        assert proc.argv == (str(claude), *_IDLE)
        assert proc.comm == "claude"
        assert proc.ppid == os.getpid()
        assert proc.uid == os.getuid()

    def test_an_unreadable_root_is_an_error_not_an_empty_table(self, tmp_path):
        from camp.launch.workspace_processes import ProcessTableUnreadable, read_table

        with pytest.raises(ProcessTableUnreadable):
            read_table(proc_root=tmp_path / "no-proc-here")

    def test_a_root_listing_no_processes_is_an_error_not_an_empty_table(self, tmp_path):
        from camp.launch.workspace_processes import ProcessTableUnreadable, read_table

        with pytest.raises(ProcessTableUnreadable):
            read_table(proc_root=tmp_path)


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="reads /proc")
class TestAPartialProcTableIsUnreadable:
    """Inside a nested PID namespace /proc lists only a few pids, so a table
    read there says "nothing running" about processes that are."""

    def _status(self, tmp_path, nspid_line):
        path = tmp_path / "status"
        path.write_text(f"Name:\tpython\nPid:\t7\n{nspid_line}\nThreads:\t1\n")
        return path

    def test_a_process_in_a_nested_pid_namespace_cannot_read_the_table(self, tmp_path):
        from camp.launch.workspace_processes import ProcessTableUnreadable, read_table

        with pytest.raises(ProcessTableUnreadable, match="namespace"):
            read_table(status_path=self._status(tmp_path, "NSpid:\t4242\t7"))

    def test_a_process_in_the_root_pid_namespace_reads_the_table(self, tmp_path):
        from camp.launch.workspace_processes import read_table

        assert read_table(status_path=self._status(tmp_path, f"NSpid:\t{os.getpid()}"))

    def test_a_status_file_without_an_nspid_line_reads_the_table(self, tmp_path):
        from camp.launch.workspace_processes import read_table

        assert read_table(status_path=self._status(tmp_path, "Gid:\t0"))

    def test_an_unreadable_status_file_is_an_error(self, tmp_path):
        from camp.launch.workspace_processes import ProcessTableUnreadable, read_table

        with pytest.raises(ProcessTableUnreadable):
            read_table(status_path=tmp_path / "no-such-status")


class TestReadTableFromPsAndLsof:
    PS = (
        "  100     1  1000 Ss   Sat Nov 29 15:37:20 2026 /usr/bin/tmux new -s x\n"
        "  200   100  1000 S+   Sat Nov 29 15:37:21 2026 claude --resume abc\n"
        "  300   100   501 S    Sun Nov 30 01:02:03 2026 /bin/sleep 30\n"
        "  400   100  1000 Z    Sun Nov 30 01:02:04 2026 (claude)\n"
    )
    LSOF = "p200\nn/work/ws/repo\np300\nn/elsewhere\n"

    def _run(self, ps_rc=0, lsof_rc=0):
        def run(argv, **kwargs):
            if argv[0] == "ps":
                return subprocess.CompletedProcess(argv, ps_rc, self.PS, "")
            return subprocess.CompletedProcess(argv, lsof_rc, self.LSOF, "")

        return run

    def test_parses_pid_parent_owner_start_command_and_cwd(self):
        from camp.launch.workspace_processes import read_table

        table = read_table(platform="darwin", run=self._run())

        by_pid = {p.pid: p for p in table}
        assert by_pid[200].ppid == 100
        assert by_pid[200].uid == 1000
        assert by_pid[200].started == "Sat Nov 29 15:37:21 2026"
        assert by_pid[200].argv == ("claude", "--resume", "abc")
        assert by_pid[200].comm == "claude"
        assert by_pid[200].cwd == Path("/work/ws/repo")
        assert by_pid[300].uid == 501
        assert by_pid[100].cwd is None

    def test_a_zombie_is_not_a_live_process(self):
        from camp.launch.workspace_processes import read_table

        table = read_table(platform="darwin", run=self._run())

        assert 400 not in {p.pid for p in table}

    def test_a_failing_ps_is_an_error_not_an_empty_table(self):
        from camp.launch.workspace_processes import ProcessTableUnreadable, read_table

        with pytest.raises(ProcessTableUnreadable):
            read_table(platform="darwin", run=self._run(ps_rc=1))

    @pytest.mark.parametrize(
        ("line", "answer"),
        [
            ("tmux attach TERM=xterm CMUX_TUI_TERMINAL_ID=term_1 HOME=/h\n", True),
            ("tmux attach TERM=xterm HOME=/h\n", False),
            ("tmux attach\n", None),
        ],
        ids=["set", "not-set", "environment-withheld"],
    )
    def test_a_variable_is_read_from_the_environment_ps_prints(self, line, answer):
        """`ps` prints only the command of a process it may not inspect, which
        must not read as "the variable is not set"."""
        from camp.launch.workspace_processes import ProcessTableUnreadable, started_with_variable

        def ask():
            return started_with_variable(
                200,
                "CMUX_TUI_TERMINAL_ID",
                platform="darwin",
                run=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, line, ""),
            )

        if answer is None:
            with pytest.raises(ProcessTableUnreadable):
                ask()
        else:
            assert ask() is answer

    def test_an_lsof_that_cannot_run_is_an_error_not_a_table_of_unknown_cwds(self):
        from camp.launch.workspace_processes import ProcessTableUnreadable, read_table

        def run(argv, **kwargs):
            if argv[0] == "lsof":
                raise FileNotFoundError("lsof")
            return self._run()(argv, **kwargs)

        with pytest.raises(ProcessTableUnreadable):
            read_table(platform="darwin", run=run)

    def test_an_lsof_that_exits_nonzero_having_listed_cwds_is_still_read(self):
        from camp.launch.workspace_processes import read_table

        table = read_table(platform="darwin", run=self._run(lsof_rc=1))

        assert {p.pid: p.cwd for p in table}[200] == Path("/work/ws/repo")


class TestDarwinStartTimeRecheck:
    """`ps -A -o lstart=` pads a single-digit day with two spaces and a
    per-pid `ps -o lstart= -p` does the same; the table parse collapses
    whitespace, so the two sides must be compared normalised."""

    def _runner(self, calls, lstart, child):
        def run(argv, **kwargs):
            calls.append((argv, kwargs.get("env")))
            if child.poll() is not None:
                return subprocess.CompletedProcess(argv, 1, "", "")
            return subprocess.CompletedProcess(argv, 0, "S    " + lstart + "\n", "")

        return run

    def _zombie_aware_runner(self, lstart, child_pid):
        """Answers as `ps` does: a child that has exited but has not been reaped is still
        listed, in state Z."""

        def run(argv, **kwargs):
            exited = os.waitid(os.P_PID, child_pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
            return subprocess.CompletedProcess(argv, 0, ("Z    " if exited else "S    ") + lstart + "\n", "")

        return run

    def test_a_killed_child_nobody_has_reaped_yet_is_gone_not_a_survivor(self, tmp_path, spawned):
        from camp.launch.workspace_processes import Proc, kill_processes

        child = spawned([str(_named_sleep(tmp_path, "sleeper")), *_IDLE], cwd=tmp_path)
        tracked = Proc(
            pid=child.pid, ppid=os.getpid(), uid=os.getuid(), started="Sat Nov 9 15:37:20 2026",
            comm="sleeper", argv=("sleeper",), cwd=tmp_path,
        )
        runner = self._zombie_aware_runner("Sat Nov  9 15:37:20 2026", child.pid)

        survivors = kill_processes([tracked], grace=0.5, platform="darwin", run=runner)

        assert survivors == []

    def test_a_process_whose_day_is_a_single_digit_is_still_signalled(self, tmp_path, spawned):
        from camp.launch.workspace_processes import Proc, kill_processes

        child = spawned([str(_named_sleep(tmp_path, "sleeper")), *_IDLE], cwd=tmp_path)
        tracked = Proc(
            pid=child.pid, ppid=1, uid=os.getuid(), started="Sat Nov 9 15:37:20 2026",
            comm="sleeper", argv=("sleeper",), cwd=tmp_path,
        )
        calls: list = []
        runner = self._runner(calls, "Sat Nov  9 15:37:20 2026", child)

        survivors = kill_processes([tracked], grace=0.2, platform="darwin", run=runner)

        assert child.wait(timeout=5) == -signal.SIGTERM
        assert survivors == []

    def test_the_table_and_the_recheck_both_read_in_the_c_locale(self, tmp_path, spawned):
        from camp.launch.workspace_processes import kill_processes, read_table

        calls: list = []
        ps = "  200   100  1000 S+   Sat Nov  9 15:37:21 2026 claude --resume abc\n"

        def run(argv, **kwargs):
            calls.append((argv[0], (kwargs.get("env") or {}).get("LC_ALL")))
            body = ps if argv[0] == "ps" else "p200\nn/work\n"
            return subprocess.CompletedProcess(argv, 0, body, "")

        table = read_table(platform="darwin", run=run)
        assert table[0].started == "Sat Nov 9 15:37:21 2026"
        kill_processes(table, grace=0.0, platform="darwin", run=run)

        assert calls and all(lc == "C" for _, lc in calls), calls


def _p(pid, ppid=1, *, uid=1000, cwd=None, argv=("x",), comm=None):
    from camp.launch.workspace_processes import Proc

    return Proc(
        pid=pid, ppid=ppid, uid=uid, started=str(pid), comm=comm or Path(argv[0]).name,
        argv=tuple(argv), cwd=Path(cwd) if cwd else None,
    )


class TestRootedIn:
    WS = Path("/state/g/worktrees/ws")

    @pytest.mark.parametrize(
        ("cwd", "argv", "expected"),
        [
            ("/state/g/worktrees/ws", ("sh",), True),
            ("/state/g/worktrees/ws/repo_a/src", ("sh",), True),
            ("/state/g/worktrees/ws-other", ("sh",), False),
            ("/elsewhere", ("sh",), False),
            ("/elsewhere", ("node", "/state/g/worktrees/ws/repo_a/server.js"), True),
            ("/elsewhere", ("node", "/state/g/worktrees/ws-other/server.js"), False),
            (None, ("tail", "-f", "/state/g/worktrees/ws/log"), True),
            (None, ("sh",), False),
        ],
    )
    def test_cwd_or_an_argument_at_or_under_the_workspace(self, cwd, argv, expected):
        from camp.launch.workspace_processes import rooted_in

        assert rooted_in(_p(5, cwd=cwd, argv=argv), self.WS) is expected


class TestSelectVictims:
    WS = Path("/ws")

    def test_spares_the_caller_every_ancestor_other_users_and_tmux_servers(self):
        from camp.launch.workspace_processes import select_victims

        table = [
            _p(1, 0, cwd="/"),
            _p(10, 1, cwd="/ws", argv=("bash",)),
            _p(11, 10, cwd="/ws", argv=("camp", "rm")),
            _p(12, 11, cwd="/ws", argv=("git", "status")),
            _p(20, 1, cwd="/ws", argv=("leaked",)),
            _p(21, 1, cwd="/ws", uid=0, argv=("rooted-owned-by-someone-else",)),
            _p(22, 1, cwd="/ws", argv=("tmux: server",), comm="tmux: server"),
            _p(23, 1, cwd="/elsewhere", argv=("unrelated",)),
        ]

        victims = select_victims(self.WS, table, uid=1000, self_pid=11)

        assert sorted(p.pid for p in victims) == [12, 20]


class TestCallerLineage:
    def test_is_the_caller_and_every_ancestor_and_nothing_else(self):
        from camp.launch.workspace_processes import caller_lineage

        table = [_p(1, 0), _p(10, 1), _p(20, 10), _p(30, 20), _p(31, 10)]

        lineage = caller_lineage(table, 30)
        assert {30, 20, 10} <= lineage
        assert 31 not in lineage


class TestAncestorsAndTmuxServer:
    def test_ancestors_walk_parent_links_to_the_root(self):
        from camp.launch.workspace_processes import ancestors

        table = [_p(1, 0), _p(2, 1), _p(3, 2), _p(4, 1)]

        assert ancestors(3, table) == {2, 1, 0}

    def test_a_parent_cycle_terminates(self):
        from camp.launch.workspace_processes import ancestors

        assert ancestors(2, [_p(2, 3), _p(3, 2)]) == {3, 2}

    @pytest.mark.parametrize(
        ("argv", "comm", "expected"),
        [
            (("tmux: server",), "tmux: server", True),
            (("/usr/bin/tmux", "new"), "tmux", True),
            (("tmuxinator", "start"), "tmuxinator", False),
            (("bash",), "bash", False),
        ],
    )
    def test_names_a_tmux_server_by_command_name(self, argv, comm, expected):
        from camp.launch.workspace_processes import is_tmux_server

        assert is_tmux_server(_p(9, argv=argv, comm=comm)) is expected


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="reads /proc")
class TestKillProcesses:
    def _tracked(self, child):
        from camp.launch.workspace_processes import read_table

        return _entry(read_table(), child.pid)

    def test_a_process_that_honours_sigterm_is_gone(self, tmp_path, spawned):
        from camp.launch.workspace_processes import kill_processes

        child = spawned([str(_named_sleep(tmp_path, "sleeper")), *_IDLE], cwd=tmp_path)

        survivors = kill_processes([self._tracked(child)])

        assert survivors == []
        assert child.wait(timeout=5) == -signal.SIGTERM

    def test_a_process_that_ignores_sigterm_is_killed_after_the_grace(self, tmp_path, spawned):
        from camp.launch.workspace_processes import kill_processes

        child = _ignores_term(spawned, tmp_path)

        survivors = kill_processes([self._tracked(child)], grace=0.3)

        assert survivors == []
        assert child.wait(timeout=5) == -signal.SIGKILL

    def test_a_pid_whose_start_time_changed_is_never_signalled(self, tmp_path, spawned):
        from camp.launch.workspace_processes import kill_processes

        child = spawned([str(_named_sleep(tmp_path, "sleeper")), *_IDLE], cwd=tmp_path)
        stale = dataclasses.replace(self._tracked(child), started="not-its-start-time")

        survivors = kill_processes([stale], grace=0.2)

        assert survivors == []
        assert child.poll() is None

    def test_an_already_exited_process_is_not_a_survivor(self, tmp_path, spawned):
        from camp.launch.workspace_processes import kill_processes

        child = spawned([str(_named_sleep(tmp_path, "sleeper")), *_IDLE], cwd=tmp_path)
        tracked = self._tracked(child)
        child.kill()
        child.wait()

        assert kill_processes([tracked], grace=0.2) == []

    def test_the_grace_is_measured_on_the_injected_clock(self, tmp_path, spawned):
        from camp.launch.workspace_processes import kill_processes

        child = _ignores_term(spawned, tmp_path)
        now = [0.0]

        def sleep(seconds):
            time.sleep(0.02)
            now[0] += seconds

        survivors = kill_processes(
            [self._tracked(child)], grace=10.0, poll_interval=1.0, clock=lambda: now[0], sleep=sleep
        )

        assert survivors == []
        assert 10.0 <= now[0] < 12.0
        assert child.wait(timeout=5) == -signal.SIGKILL
