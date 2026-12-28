"""Real-tmux test for `stop_workspace` (task/stopping-a-workspace-reconciles-
previews-kills-and-checks).

Drives a REAL tmux 3.7c server on a throwaway `-L` socket: `_REAL_TMUX` is
captured by absolute path at import time, before the autouse `_sandbox_tmux`
fixture in `conftest.py` rewrites `PATH` to a no-server stub for the rest of
the suite, and a thin `tmux` wrapper on `PATH` transparently redirects every
call `camp.launch.tmux.Tmux` makes onto the isolated socket.

No pty is needed here — nothing under test reads keystrokes; the two windows are created directly through
tmux's own CLI before `stop_workspace` (production code, unmodified) is
called against them.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.needs_tmux

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

# Captured NOW, before conftest's _sandbox_tmux fixture prepends a stub to
# PATH for every other test in the suite.
_REAL_TMUX = shutil.which("tmux")


def _sock_run(sock: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_REAL_TMUX, "-L", sock, *args], capture_output=True, text=True, timeout=5
    )


def redirected_tmux_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str):
    """A throwaway real tmux server, reached by every `tmux` call this
    process's production code makes (`Tmux._run(["tmux", ...])` resolves the
    bare name against `PATH`) — a wrapper first on `PATH` redirects it onto
    an isolated `-L` socket named `<prefix>_<pid>_<id>`. Yields the socket
    name and kills the server on the way out.

    A generator the fixtures delegate to with `yield from`, so the
    redirection is spelled once for both real-tmux modules: this one and
    `test_stop_cli_real_tmux.py`, which drives the same server through the
    CLI entry point.
    """
    sock = f"{prefix}_{os.getpid()}_{id(object())}"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "tmux"
    wrapper.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        f"os.execv({_REAL_TMUX!r}, [{_REAL_TMUX!r}, '-L', {sock!r}, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), os.environ.get("PATH", "")]))
    try:
        yield sock
    finally:
        subprocess.run(
            [_REAL_TMUX, "-L", sock, "kill-server"], capture_output=True, timeout=5
        )


@pytest.fixture()
def real_tmux_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """This module's throwaway real tmux server — see `redirected_tmux_socket`."""
    yield from redirected_tmux_socket(tmp_path, monkeypatch, "camp_stop_e2e")


@pytest.mark.skipif(_REAL_TMUX is None, reason="no tmux binary on PATH (captured at import time)")
def test_stop_workspace_kills_a_real_session_and_previews_the_sleep_window(
    real_tmux_socket: str, tmp_path: Path
) -> None:
    from camp.launch.naming import workspace_session_name
    from camp.launch.stop_workspace import Stopped, stop_workspace
    from camp.launch.tmux import Tmux

    sock = real_tmux_socket
    session = workspace_session_name("g", "slug")

    # Two windows: the session's own first window (an idle shell), and a
    # second running `sleep` — the process the preview must name as
    # foreground.
    created = _sock_run(sock, "new-session", "-d", "-s", session, "-n", "shell")
    assert created.returncode == 0, created.stderr
    opened = _sock_run(sock, "new-window", "-t", session, "-n", "work", "sleep", "100000")
    assert opened.returncode == 0, opened.stderr

    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()

    lines: list[str] = []
    outcome = stop_workspace(
        "g",
        "slug",
        ws_dir,
        tmux=Tmux(),
        poll_timeout=5.0,
        poll_interval=0.05,
        emit=lines.append,
    )

    assert isinstance(outcome, Stopped)
    assert outcome.tmux_session == session

    foreground = [row for row in outcome.preview.windows if row.kind == "foreground"]
    assert len(foreground) == 1
    assert foreground[0].command == "sleep"

    after = _sock_run(sock, "has-session", "-t", f"={session}")
    assert after.returncode != 0


@pytest.mark.skipif(_REAL_TMUX is None, reason="no tmux binary on PATH (captured at import time)")
def test_the_clients_showing_a_panes_session_are_the_ones_attached_to_it(real_tmux_socket: str) -> None:
    import pty

    from camp.launch.tmux import Tmux

    sock = real_tmux_socket
    panes = {}
    for name in ("shown", "detached"):
        made = _sock_run(sock, "new-session", "-d", "-s", name, "-P", "-F", "#{pane_pid}", "sleep", "100000")
        assert made.returncode == 0, made.stderr
        panes[name] = int(made.stdout)
    ours, theirs = pty.openpty()
    client = subprocess.Popen(
        [_REAL_TMUX, "-L", sock, "attach-session", "-t", "=shown"],
        stdin=theirs, stdout=theirs, stderr=theirs, env={**os.environ, "TERM": "xterm"}, start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not _sock_run(sock, "list-clients").stdout.strip():
            assert time.monotonic() < deadline, "the client never attached"
            time.sleep(0.05)

        assert Tmux().clients_showing({panes["shown"]}) == [client.pid]
        assert Tmux().clients_showing({panes["detached"]}) == []
        assert Tmux().clients_showing({1}) is None
    finally:
        client.kill()
        client.wait()
        os.close(ours)
        os.close(theirs)


@pytest.mark.skipif(_REAL_TMUX is None, reason="no tmux binary on PATH (captured at import time)")
@pytest.mark.parametrize("server_started_in_cmux", [False, True])
def test_a_pane_knows_whether_the_terminal_it_is_typed_in_is_a_cmux_one(
    real_tmux_socket: str, tmp_path: Path, server_started_in_cmux: bool
) -> None:
    """One session shown in a cmux tab and in an ssh login at once: the
    command typed in each is told about that terminal, whichever kind of
    terminal started the server."""
    import pty

    sock = real_tmux_socket
    plain = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE", "CMUX_TUI_TERMINAL_ID")}
    plain["TERM"] = "xterm"
    in_cmux = {**plain, "CMUX_TUI_TERMINAL_ID": "term_1"}
    ask = tmp_path / "ask.py"
    ask.write_text(
        "import os, sys\n"
        f"sys.path.insert(0, {str(_PLUGIN_DIR)!r})\n"
        "from camp.attach.prefix_warning import inside_cmux_terminal\n"
        "out = sys.argv[1]\n"
        "open(out + '.part', 'w').write(str(inside_cmux_terminal()))\n"
        "os.rename(out + '.part', out)\n",
        encoding="utf-8",
    )
    made = subprocess.run(
        [_REAL_TMUX, "-L", sock, "-f", "/dev/null", "new-session", "-d", "-s", "work", "/bin/sh"],
        env=in_cmux if server_started_in_cmux else plain, capture_output=True, text=True, timeout=5,
    )
    assert made.returncode == 0, made.stderr

    def wait_for(ready, what: str) -> None:
        deadline = time.monotonic() + 10
        while not ready():
            assert time.monotonic() < deadline, what
            time.sleep(0.05)

    clients, fds, keyboards = [], [], {}
    try:
        for name, env in (("cmux", in_cmux), ("ssh", plain)):
            ours, theirs = pty.openpty()
            fds += [ours, theirs]
            keyboards[name] = ours
            clients.append(
                subprocess.Popen(
                    [_REAL_TMUX, "-L", sock, "attach-session", "-t", "=work"],
                    stdin=theirs, stdout=theirs, stderr=theirs, env=env, start_new_session=True,
                )
            )
        wait_for(
            lambda: len(_sock_run(sock, "list-clients").stdout.splitlines()) == 2, "the clients never attached"
        )

        answers = {}
        for name in ("cmux", "ssh", "cmux"):
            out = tmp_path / f"answer-{len(answers)}-{name}"
            os.write(keyboards[name], f"{sys.executable} {ask} {out}\r".encode())
            wait_for(out.exists, f"no answer to the command typed in {name}")
            answers[out.name] = out.read_text(encoding="utf-8")

        assert list(answers.values()) == ["True", "False", "True"]

        # Nobody is looking at this session, so the clients of the other one
        # say nothing about it and the pane's own environment decides.
        out = tmp_path / "answer-detached"
        _sock_run(sock, "new-session", "-d", "-s", "unseen", f"{sys.executable} {ask} {out}")
        wait_for(out.exists, "no answer from the detached session")
        assert out.read_text(encoding="utf-8") == str(server_started_in_cmux)
    finally:
        for client in clients:
            client.kill()
            client.wait()
        for fd in fds:
            os.close(fd)
