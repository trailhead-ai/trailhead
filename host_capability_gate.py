"""Leave out the tests whose capability the host denies, and say so.

Some tests need an operation the Claude Code sandbox (macOS Seatbelt) forbids. Each such test
carries the marker of the capability it needs:

- `needs_unix_socket`: the test binds or listens on a Unix-domain socket.
- `needs_process_table`: the test, or the code it runs, reads processes it did not start.
- `needs_tmux`: the test starts a real tmux server.
- `needs_local_ssh`: the test drives the real `ssh` client to a listener on this machine's loopback address.
- `needs_cmux`: the test drives a real cmux server, from cmux installed where camp looks for it by
  default (the cmux NIGHTLY app on a Mac, `~/.local/bin/cmux-tui` on Linux). Hosts without it,
  which CI is, leave these tests out.
- `needs_fzf`: the test runs the real fzf (its fuzzy matcher is the subject), found on PATH. CI installs
  it; a host without it leaves these tests out.
- `needs_linux_proc`: the subject, or a fixture the test cannot do without, reads Linux's `/proc` by
  design. Hosts without it (macOS, sandboxed or not) leave these tests out; Linux, which CI is, runs them.

A capability is probed once per test-run process, by attempting the operation for real (never by
reading an environment variable; `linux_proc` reads `/proc/self/stat`), and only when a collected test
needs it. A test that needs a
missing capability is deselected, not skipped, so CI's skipped-count ceiling is untouched and CI,
which is never sandboxed, runs everything. A test is marked only when its failure root cause is the
capability being denied; a denial raised inside a test body is never converted into a skip.

The run's closing line names each missing capability and how many tests it left out, so a green
sandboxed run does not read as full coverage. Under pytest-xdist the workers collect and deselect;
each reports its counts through `workeroutput` and the controller prints the line from them. The
root `conftest.py` imports the collection and controller hooks (`tier_closing_line` writes the
closing line); the tool configs (`tools/craft`, `tools/lore`, `tools/camp`), which resolve their
own rootdir, load this module with `-p`.

`PROBES` maps a capability to a zero-argument callable answering "is it available?". It is the seam
a test replaces to vary the answer.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import os
import tempfile
import threading
from collections.abc import Callable, Mapping, MutableMapping
from pathlib import Path

import pytest

CLOSING_PREFIX = "left out on this host: "
_SANDBOX_DENIED = "run from a host terminal (outside the sandbox)"
# Where the tests of a capability that is missing do run, for the closing line.
WHERE_THEY_RUN = {
    "unix_socket": _SANDBOX_DENIED,
    "process_table": _SANDBOX_DENIED,
    "tmux": _SANDBOX_DENIED,
    "local_ssh": _SANDBOX_DENIED,
    "linux_proc": "run on Linux (CI runs them)",
    "cmux": "run on a host with cmux installed (CI has none)",
    "fzf": "run on a host with fzf installed (CI has it)",
}
_MARKER_PREFIX = "needs_"
_COUNTS_KEY = "host_capability_left_out"
_STASH = pytest.StashKey[dict]()
_PROBE_TIMEOUT = 10


def probe_unix_socket(
    *, tmp_root: Path | None = None, socket_factory: Callable[..., socket.socket] = socket.socket
) -> bool:
    """True when a Unix-domain socket can be bound and listened on in a fresh temp directory."""
    with tempfile.TemporaryDirectory(prefix="hcg-", dir=tmp_root) as scratch:
        try:
            sock = socket_factory(socket.AF_UNIX, socket.SOCK_STREAM)
        except PermissionError:
            return False
        try:
            sock.bind(str(Path(scratch) / "s"))
            sock.listen(1)
        except PermissionError:
            return False
        finally:
            sock.close()
    return True


def probe_process_table(*, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> bool:
    """True when `ps -axo pid=` lists processes (exit 0)."""
    try:
        done = runner(["ps", "-axo", "pid="], capture_output=True, text=True, timeout=_PROBE_TIMEOUT)
    except (FileNotFoundError, PermissionError):
        return False
    return done.returncode == 0


def probe_tmux(
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
    tmp_root: Path | None = None,
) -> bool:
    """True when a throwaway tmux server starts on its own socket in a fresh temp directory.

    The operator's default tmux server is never touched. With tmux not installed the answer is True:
    the tests that need it are left to the guard that already handles a missing tmux.
    """
    tmux = which("tmux")
    if tmux is None:
        return True
    with tempfile.TemporaryDirectory(prefix="hcg-", dir=tmp_root) as scratch:
        sock = str(Path(scratch) / "p")
        try:
            started = runner(
                [tmux, "-S", sock, "new-session", "-d"], capture_output=True, text=True, timeout=_PROBE_TIMEOUT
            )
            return started.returncode == 0
        finally:
            runner([tmux, "-S", sock, "kill-server"], capture_output=True, text=True, timeout=_PROBE_TIMEOUT)


def probe_local_ssh(
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
    listener_factory: Callable[..., socket.socket] = socket.socket,
) -> bool:
    """True when `ssh` reaches a TCP listener on 127.0.0.1.

    A listener on an ephemeral port is opened and `ssh` is pointed at it; the answer is whether the
    listener was connected to, whatever ssh then made of it (the listener never speaks, so ssh gives up
    on the banner). The Claude Code sandbox routes ssh through a proxy that never reaches it. Only
    read-only defaults are used: no identity is offered (nothing is ever authenticated), no agent, a
    throwaway known-hosts file, and the operator's ssh config and keys are not written. With no `ssh`
    installed the answer is True: the tests that need it are left to their own guard.
    """
    ssh = which("ssh")
    if ssh is None:
        return True
    listener = listener_factory(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(_PROBE_TIMEOUT)
        port = listener.getsockname()[1]
        accepted = threading.Event()

        def accept() -> None:
            try:
                listener.accept()[0].close()
            except OSError:
                return
            accepted.set()

        # accepting while ssh runs sees a connection that closes again before it is looked for afterwards
        acceptor = threading.Thread(target=accept, daemon=True)
        acceptor.start()
        try:
            runner(
                [
                    ssh, "-o", "BatchMode=yes", "-o", "ConnectTimeout=2", "-o", "IdentityAgent=none",
                    "-o", "IdentitiesOnly=yes", "-o", "UserKnownHostsFile=/dev/null",
                    "-o", "StrictHostKeyChecking=no", "-p", str(port), "127.0.0.1", "true",
                ],
                capture_output=True, text=True, timeout=_PROBE_TIMEOUT,
            )
        except (subprocess.TimeoutExpired, OSError):
            pass
        acceptor.join(timeout=0.5)
        return accepted.is_set()
    finally:
        listener.close()


def probe_linux_proc(*, proc_root: Path = Path("/proc")) -> bool:
    """True when `<proc_root>/self/stat` can be read, as it can on Linux."""
    try:
        (proc_root / "self" / "stat").read_bytes()
    except OSError:
        return False
    return True


def cmux_candidates(home: str | None = None) -> list[Path]:
    """Where camp looks for cmux when a host names no `cmux_bin`."""
    home_dir = Path(home if home is not None else os.path.expanduser("~"))
    return [
        Path("/Applications/cmux NIGHTLY.app/Contents/Resources/bin/cmux"),
        home_dir / ".local" / "bin" / "cmux-tui",
    ]


def probe_cmux(*, candidates: list[Path] | None = None) -> bool:
    """True when one of camp's default cmux binaries is an executable file."""
    paths = cmux_candidates() if candidates is None else candidates
    return any(path.is_file() and os.access(path, os.X_OK) for path in paths)


def probe_fzf(*, which: Callable[[str], str | None] = shutil.which) -> bool:
    """True when fzf is on PATH."""
    return which("fzf") is not None


PROBES: dict[str, Callable[[], bool]] = {
    "unix_socket": probe_unix_socket,
    "process_table": probe_process_table,
    "tmux": probe_tmux,
    "local_ssh": probe_local_ssh,
    "linux_proc": probe_linux_proc,
    "cmux": probe_cmux,
    "fzf": probe_fzf,
}
_RESULTS: dict[str, bool] = {}


def is_available(
    name: str,
    probes: Mapping[str, Callable[[], bool]] | None = None,
    cache: MutableMapping[str, bool] | None = None,
) -> bool:
    """The capability's probe answer, computed once per cache (the process's by default)."""
    probes = PROBES if probes is None else probes
    cache = _RESULTS if cache is None else cache
    if name not in cache:
        cache[name] = bool(probes[name]())
    return cache[name]


def _needed(item: pytest.Item) -> list[str]:
    names = {m.name[len(_MARKER_PREFIX):] for m in item.iter_markers() if m.name.startswith(_MARKER_PREFIX)}
    return sorted(n for n in names if n in PROBES)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    kept, left_out = [], []
    per_capability: dict[str, int] = {}
    for item in items:
        missing = [name for name in _needed(item) if not is_available(name)]
        if missing:
            left_out.append(item)
            for name in missing:
                per_capability[name] = per_capability.get(name, 0) + 1
        else:
            kept.append(item)
    if not left_out:
        return
    config.hook.pytest_deselected(items=left_out)
    items[:] = kept
    report = {"total": len(left_out), "per_capability": per_capability}
    config.stash[_STASH] = report
    if hasattr(config, "workeroutput"):
        config.workeroutput[_COUNTS_KEY] = report


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    report = getattr(node, "workeroutput", {}).get(_COUNTS_KEY)
    config = node.config
    if report and report["total"] >= config.stash.get(_STASH, {"total": 0})["total"]:
        config.stash[_STASH] = report


def _plural(n: int) -> str:
    return f"{n} test" if n == 1 else f"{n} tests"


def closing_line(report: Mapping | None) -> str | None:
    if not report:
        return None
    by_place: dict[str, list[str]] = {}
    for name, n in sorted(report["per_capability"].items()):
        by_place.setdefault(WHERE_THEY_RUN[name], []).append(f"{name} ({_plural(n)})")
    segments = "; ".join(f"{', '.join(names)} {place}" for place, names in sorted(by_place.items()))
    return f"{CLOSING_PREFIX}{segments} — {_plural(report['total'])} left out in all"


def write_closing_line(config) -> None:
    """Print the closing line when this run left tests out. `tier_closing_line` calls it, ahead of its own
    line, so the tiers line stays the last line of the run."""
    if hasattr(config, "workerinput"):
        return
    line = closing_line(config.stash.get(_STASH, None))
    if line:
        config.get_terminal_writer().line(line)
