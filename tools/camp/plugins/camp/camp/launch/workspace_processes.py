"""The process table `camp rm` reads, and the signals it sends.

`read_table` answers from `/proc` on Linux and from `ps` plus `lsof` on darwin.
A table it cannot read is :class:`ProcessTableUnreadable`, never an empty list:
`camp rm` reads "no process found" as permission to delete, so "could not
tell" must not look like it.

`kill_processes` signals each process once with SIGTERM, waits a grace for it to
exit, then sends SIGKILL to what remains. Every signal is preceded by a re-read
of the process's start time; a pid whose start time no longer matches the one
recorded belongs to a different process and is never signalled.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Collection, Iterable, Sequence

GRACE_SECONDS = 3.0
POLL_INTERVAL_SECONDS = 0.05
KILL_SETTLE_SECONDS = 1.0

_PS_ARGV = ["ps", "-A", "-o", "pid=,ppid=,uid=,stat=,lstart=,command="]
_PS_ENVIRONMENT_ARGV = ["ps", "-E", "-ww", "-o", "command=", "-p"]
_LSOF_ARGV = ["lsof", "-a", "-d", "cwd", "-Fpn"]
_TOOL_TIMEOUT_SECONDS = 10.0


class ProcessTableUnreadable(Exception):
    """Camp could not read the process table."""


@dataclass(frozen=True)
class Proc:
    """One process. `started` is an opaque token that identifies this
    incarnation of the pid; `cwd` is None when it could not be read."""

    pid: int
    ppid: int
    uid: int
    started: str
    comm: str
    argv: tuple[str, ...]
    cwd: Path | None


def _is_darwin(platform: str | None) -> bool:
    return (platform or sys.platform) == "darwin"


def _c_locale_env() -> dict[str, str]:
    """The environment every `ps`/`lsof` runs under: English month and day
    names, so the start time read for the table and the one read before each
    signal are spelled the same way."""
    return {**os.environ, "LC_ALL": "C"}


def _normalise_start(text: str) -> str:
    """`ps` pads a single-digit day with a second space; the table parse
    collapses it."""
    return " ".join(text.split())


def read_table(
    *,
    proc_root: Path = Path("/proc"),
    status_path: Path = Path("/proc/self/status"),
    platform: str | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> list[Proc]:
    if _is_darwin(platform):
        table = _read_ps(run)
    else:
        _require_root_pid_namespace(Path(status_path))
        table = _read_proc(Path(proc_root))
    if not table:
        raise ProcessTableUnreadable("the process table listed no processes")
    return table


def _require_root_pid_namespace(status_path: Path) -> None:
    """Refuse a `/proc` that may list only part of the machine.

    A process in a nested PID namespace (a container, a sandbox) sees only
    that namespace's pids, so its table reads "nothing running" about
    processes that are. `NSpid` lists the process's pid in each namespace
    from the one `/proc` belongs to down to its own; more than one value
    means this is not the root namespace.
    """
    try:
        status = status_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ProcessTableUnreadable(f"cannot read {status_path}: {exc}") from exc
    for line in status.splitlines():
        if line.startswith("NSpid:") and len(line.split()[1:]) > 1:
            raise ProcessTableUnreadable(
                "this process runs in a nested PID namespace, so /proc lists only part of the machine"
            )


def _read_proc(root: Path) -> list[Proc]:
    try:
        entries = [e for e in os.listdir(root) if e.isdigit()]
    except OSError as exc:
        raise ProcessTableUnreadable(f"cannot list {root}: {exc}") from exc
    table = []
    for entry in entries:
        proc = _read_proc_entry(root / entry, int(entry))
        if proc is not None:
            table.append(proc)
    return table


def _parse_stat(text: str) -> tuple[str, str, int, str]:
    comm = text[text.index("(") + 1 : text.rindex(")")]
    rest = text[text.rindex(")") + 2 :].split()
    return comm, rest[0], int(rest[1]), rest[19]


def _read_proc_entry(directory: Path, pid: int) -> Proc | None:
    try:
        comm, state, ppid, started = _parse_stat((directory / "stat").read_text(encoding="utf-8", errors="replace"))
        if state in ("Z", "X"):
            return None
        uid = os.stat(directory).st_uid
        raw = (directory / "cmdline").read_bytes()
    except (OSError, ValueError, IndexError):
        return None
    argv = tuple(a.decode(errors="replace") for a in raw.split(b"\0") if a)
    try:
        link = os.readlink(directory / "cwd")
        cwd = Path(link.removesuffix(" (deleted)"))
    except OSError:
        cwd = None
    return Proc(pid=pid, ppid=ppid, uid=uid, started=started, comm=comm, argv=argv, cwd=cwd)


def _read_ps(run) -> list[Proc]:
    ps = _tool(run, _PS_ARGV)
    cwds = _read_lsof_cwds(run)
    table = []
    for line in ps.stdout.splitlines():
        parts = line.split(None, 9)
        if len(parts) < 10 or not (parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit()):
            continue
        if parts[3].startswith("Z"):
            continue
        argv = tuple(parts[9].split())
        pid = int(parts[0])
        table.append(
            Proc(
                pid=pid,
                ppid=int(parts[1]),
                uid=int(parts[2]),
                started=_normalise_start(" ".join(parts[4:9])),
                comm=Path(argv[0]).name,
                argv=argv,
                cwd=cwds.get(pid),
            )
        )
    return table


def _read_lsof_cwds(run) -> dict[int, Path]:
    done = _tool(run, _LSOF_ARGV, strict=False)
    cwds: dict[int, Path] = {}
    pid = None
    for line in done.stdout.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            cwds[pid] = Path(line[1:])
    if not cwds and done.returncode != 0:
        raise ProcessTableUnreadable(f"{_LSOF_ARGV[0]} exited {done.returncode} and listed no working directories")
    return cwds


def started_with_variable(
    pid: int,
    name: str,
    *,
    proc_root: Path = Path("/proc"),
    platform: str | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> bool:
    """Whether process *pid* was started with the environment variable *name*
    set to something. Raises :class:`ProcessTableUnreadable` when its
    environment cannot be read, or reads as empty: darwin's `ps` leaves the
    environment out, without an error, for a process it may not inspect.
    """
    if _is_darwin(platform):
        # The arguments and the environment come as one line of words.
        words = _tool(run, [*_PS_ENVIRONMENT_ARGV, str(pid)]).stdout.split()
    else:
        try:
            raw = (Path(proc_root) / str(pid) / "environ").read_bytes()
        except OSError as exc:
            raise ProcessTableUnreadable(f"cannot read the environment of process {pid}: {exc}") from exc
        words = raw.decode(errors="replace").split("\0")
    variables = [w for w in words if re.match(r"[A-Za-z_]\w*=", w)]
    if not variables:
        raise ProcessTableUnreadable(f"process {pid} shows no environment")
    return any(v.startswith(f"{name}=") and v != f"{name}=" for v in variables)


def _tool(run, argv: list[str], *, strict: bool = True) -> subprocess.CompletedProcess:
    try:
        done = run(
            argv, capture_output=True, text=True, timeout=_TOOL_TIMEOUT_SECONDS, env=_c_locale_env()
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProcessTableUnreadable(f"cannot run {argv[0]}: {exc}") from exc
    if strict and done.returncode != 0:
        raise ProcessTableUnreadable(f"{argv[0]} exited {done.returncode}")
    return done


def path_under(path: str | Path, root: str | Path) -> bool:
    p, r = os.path.normpath(path), os.path.normpath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def rooted_in(proc: Proc, workspace: Path) -> bool:
    """Whether *proc*'s cwd, or any argv token, is at or under *workspace*."""
    roots = {os.path.normpath(workspace), os.path.realpath(workspace)}
    if proc.cwd is not None and any(path_under(proc.cwd, r) for r in roots):
        return True
    return any(
        os.path.isabs(token) and any(path_under(token, r) for r in roots) for token in proc.argv
    )


def ancestors(pid: int, table: Iterable[Proc]) -> set[int]:
    parent = {p.pid: p.ppid for p in table}
    found: set[int] = set()
    current = parent.get(pid)
    while current is not None and current not in found:
        found.add(current)
        current = parent.get(current)
    return found


def is_tmux_server(proc: Proc) -> bool:
    names = [proc.comm, Path(proc.argv[0]).name if proc.argv else "", proc.argv[0] if proc.argv else ""]
    return any(n == "tmux" or n.startswith("tmux:") for n in names)


def caller_lineage(table: Iterable[Proc], self_pid: int) -> frozenset[int]:
    """The calling process and every ancestor of it. A session running `camp rm`
    on its own workspace is in here: it is ending the work deliberately, so
    neither the guard counts it nor the kill touches it."""
    return frozenset(ancestors(self_pid, table) | {self_pid})


class CallerPlaceUnknown(Exception):
    """Camp cannot tell which terminals it is running in."""


def caller_lineage_through_tmux(table: Sequence[Proc], self_pid: int, tmux) -> frozenset[int]:
    """:func:`caller_lineage`, and, when the caller runs in a tmux pane, the
    lineage of every client showing that pane's session.

    A tmux server is no child of the terminal it is viewed from, so the
    caller's own ancestors stop at the server; its clients lead back to the
    terminals the caller is really in. tmux not saying which clients those are
    raises :class:`CallerPlaceUnknown`, as does a client that itself runs in
    tmux: the outer tmux may be another server, which camp has no way to ask.
    """
    lineage = caller_lineage(table, self_pid)
    if not any(p.pid in lineage and is_tmux_server(p) for p in table):
        return lineage
    clients = tmux.clients_showing(lineage)
    if clients is None:
        raise CallerPlaceUnknown("camp runs in tmux, and tmux did not say which terminals show its session")
    # The clients themselves are tmux too, so only what they run under is looked at.
    around = set().union(*(ancestors(client, table) for client in clients))
    if any(p.pid in around and is_tmux_server(p) for p in table):
        raise CallerPlaceUnknown("camp runs in a tmux that is itself shown inside tmux; run it from outside tmux")
    return lineage.union(around, clients)


def select_victims(
    workspace: Path, table: Sequence[Proc], *, uid: int, self_pid: int, spare: Collection[int] = ()
) -> list[Proc]:
    """The user's processes rooted in *workspace*, minus the caller, its
    ancestors, the pids in *spare*, and tmux servers.

    A tmux server hosts every workspace's session; one whose own cwd landed in
    this workspace must not take the others down with it.
    """
    spared = caller_lineage(table, self_pid).union(spare)
    return [
        p
        for p in table
        if p.uid == uid and p.pid not in spared and not is_tmux_server(p) and rooted_in(p, workspace)
    ]


def _start_of(pid: int, *, proc_root: Path, platform: str | None, run) -> str | None:
    """The start token of the live process at *pid*, or None when none is."""
    if _is_darwin(platform):
        try:
            done = run(
                ["ps", "-o", "stat=,lstart=", "-p", str(pid)],
                capture_output=True,
                text=True,
                timeout=_TOOL_TIMEOUT_SECONDS,
                env=_c_locale_env(),
            )
        except (OSError, subprocess.SubprocessError):
            return None
        state, _, start = done.stdout.strip().partition(" ")
        start = _normalise_start(start)
        return start if done.returncode == 0 and start and not state.startswith("Z") else None
    try:
        stat_text = (Path(proc_root) / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
        _, state, _, started = _parse_stat(stat_text)
    except (OSError, ValueError, IndexError):
        return None
    return None if state in ("Z", "X") else started


def kill_processes(
    procs: Iterable[Proc],
    *,
    grace: float = GRACE_SECONDS,
    poll_interval: float = POLL_INTERVAL_SECONDS,
    proc_root: Path = Path("/proc"),
    platform: str | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Proc]:
    """SIGTERM each of *procs*, SIGKILL what outlasts *grace*; return survivors."""

    def alive(p: Proc) -> bool:
        return _start_of(p.pid, proc_root=proc_root, platform=platform, run=run) == p.started

    def signal_all(targets: list[Proc], sig: int) -> None:
        for p in targets:
            if not alive(p):
                continue
            try:
                os.kill(p.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass

    def wait_for_exit(targets: list[Proc], window: float) -> list[Proc]:
        deadline = clock() + window
        remaining = [p for p in targets if alive(p)]
        while remaining and clock() < deadline:
            sleep(poll_interval)
            remaining = [p for p in remaining if alive(p)]
        return remaining

    targets = list(procs)
    signal_all(targets, signal.SIGTERM)
    remaining = wait_for_exit(targets, grace)
    if not remaining:
        return []
    signal_all(remaining, signal.SIGKILL)
    return wait_for_exit(remaining, KILL_SETTLE_SECONDS)
