"""Real-tmux end-to-end tests for `camp rm` stopping the workspace's session
and refusing on a conversation running inside it.

Drives a REAL tmux server on a throwaway `-L` socket through
`redirected_tmux_socket`, borrowed from `test_stop_workspace_real_tmux.py`: a
thin `tmux` wrapper first on `PATH` redirects every call camp makes onto the
isolated socket, so the subprocess `camp rm` runs speaks to it. The process
that is the conversation stand-in is a copy of `sh` named `claude`, idling on `read`, started
as the session's own command, so its ancestor is the real tmux server — the
process table is read for real, and nothing about tmux is faked.

Test contract:
- `camp rm` stops the workspace's real tmux session, then removes the workspace.
- A claude process running in the real session, rooted in the workspace, blocks
  `camp rm` and leaves the session and the process alone; `--force` kills the
  process, stops the session and removes the workspace.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from ._helpers import copy_executable
from .test_camp_remove_cli import _camp, _manifest_path, _provision_removable_workspace
from .test_stop_workspace_real_tmux import _REAL_TMUX, _sock_run, redirected_tmux_socket


@pytest.fixture()
def real_tmux_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    yield from redirected_tmux_socket(tmp_path, monkeypatch, "camp_rm_e2e")


def _session_exists(sock: str, session: str) -> bool:
    return _sock_run(sock, "has-session", "-t", f"={session}").returncode == 0


def _pane_pid(sock: str, session: str) -> int:
    listed = _sock_run(sock, "list-panes", "-t", f"={session}", "-F", "#{pane_pid}")
    assert listed.returncode == 0, listed.stderr
    return int(listed.stdout.split()[0])


@pytest.mark.needs_tmux
@pytest.mark.needs_process_table
@pytest.mark.skipif(_REAL_TMUX is None, reason="no tmux binary on PATH (captured at import time)")
def test_camp_rm_stops_the_real_session_and_removes_the_workspace(
    real_tmux_socket: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from camp.launch.naming import workspace_session_name

    sock = real_tmux_socket
    remove_env = _provision_removable_workspace(tmp_path, monkeypatch)
    session = workspace_session_name("rmgroup", "ws-slug")
    created = _sock_run(sock, "new-session", "-d", "-s", session, "-c", str(remove_env["ws_dir"]))
    assert created.returncode == 0, created.stderr
    assert _session_exists(sock, session)

    r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

    assert r.returncode == 0, r.stderr
    assert not _session_exists(sock, session)
    assert not remove_env["ws_dir"].exists()
    assert not _manifest_path(remove_env).exists()


@pytest.mark.needs_tmux
@pytest.mark.needs_process_table
@pytest.mark.skipif(_REAL_TMUX is None, reason="no tmux binary on PATH (captured at import time)")
def test_a_claude_running_in_the_real_session_blocks_camp_rm_and_force_kills_it(
    real_tmux_socket: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from camp.launch.naming import workspace_session_name

    from .test_camp_remove_cli import _is_gone

    sock = real_tmux_socket
    remove_env = _provision_removable_workspace(tmp_path, monkeypatch)
    session = workspace_session_name("rmgroup", "ws-slug")
    standin_dir = tmp_path / "standins"
    standin_dir.mkdir()
    claude = standin_dir / "claude"
    copy_executable(shutil.which("sh"), claude)
    created = _sock_run(
        sock, "new-session", "-d", "-s", session, "-c", str(remove_env["ws_dir"]), f"{claude} -c 'read _'"
    )
    assert created.returncode == 0, created.stderr
    claude_pid = _pane_pid(sock, session)

    refused = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

    assert refused.returncode != 0, refused.stderr
    assert f"pid {claude_pid}" in refused.stderr, refused.stderr
    assert "--force" in refused.stderr, refused.stderr
    assert _session_exists(sock, session), "a refused removal stops nothing"
    assert remove_env["ws_dir"].is_dir()

    forced = _camp(remove_env, "rm", "--force", "ws-slug", "--group", "rmgroup")

    assert forced.returncode == 0, forced.stderr
    assert not _session_exists(sock, session)
    assert _is_gone(claude_pid)
    assert not remove_env["ws_dir"].exists()
