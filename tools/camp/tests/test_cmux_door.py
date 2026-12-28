"""`camp attach` on a host switched to cmux, against a stand-in cmux command
line: which row it shows and where it hands the terminal, and that a cmux that
refuses or does not answer is reported in cmux's own words, never as a
traceback or a hang."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
_TESTS_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from test_one_door_real_tmux import _wire_group_listing  # noqa: E402
from test_stop_cli import _run  # noqa: E402


def _host_using_cmux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cmux_bin: Path) -> None:
    """Make this host ``h``, switched to the cmux at *cmux_bin*, with one
    workspace ``w`` in the group ``g``."""
    from camp.group.manifest import workspace_dir

    config_dir = tmp_path / "config"
    (config_dir / "groups").mkdir(parents=True)
    (config_dir / "hosts.toml").write_text(
        f'self_name = "h"\nsession_backend = "cmux"\ncmux_bin = "{cmux_bin}"\n', encoding="utf-8"
    )
    (config_dir / "groups" / "g.toml").write_text(
        '[group]\nname = "g"\n\n[[members]]\nname = "m"\nrepo_root = "/tmp/x"\n', encoding="utf-8"
    )
    monkeypatch.setenv("CAMP_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("CAMP_STATE_DIR", str(tmp_path / "state"))
    ws_dir = workspace_dir("g", "w", env={"CAMP_STATE_DIR": str(tmp_path / "state")})
    ws_dir.mkdir(parents=True)
    _wire_group_listing(monkeypatch, ws_dir=ws_dir, slug="w")


def _open_from_a_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, focus: str
) -> tuple[int, Path, list[str], list[list[str]]]:
    """Run `camp attach w` from a terminal on a host whose cmux holds the
    session's row beside another one, and answers a focus by running the shell
    text *focus*. Returns the exit code, the cmux command line, the calls it
    got other than the row lookups, and the commands the terminal was handed to."""
    import camp.host.handoff as handoff

    cmux, record = tmp_path / "cmux", tmp_path / "calls"
    cmux.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *"workspace list "*) echo \'[{"id": "ws_other", "name": "g/other@h"}, '
        '{"id": "ws_row7", "name": "g/w@h"}]\' ;;\n'
        f'  *) echo "$*" >> "{record}"; {focus} ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    cmux.chmod(0o755)
    _host_using_cmux(tmp_path, monkeypatch, cmux)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    handed: list[list[str]] = []
    monkeypatch.setattr(handoff, "handoff", lambda argv: handed.append(list(argv)))

    code = _run(["attach", "w", "--group", "g"], monkeypatch)
    calls = record.read_text(encoding="utf-8").splitlines() if record.exists() else []
    return code, cmux, calls, handed


@pytest.mark.parametrize("inside", [False, True], ids=["outside-cmux", "inside-cmux"])
def test_attach_shows_the_row_and_opens_the_text_client_only_outside_cmux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, inside: bool
) -> None:
    """cmux's text client opens on the row its server last focused, so camp
    focuses the session's own row before it hands over the terminal. Inside
    cmux the focus is the whole handover."""
    if inside:
        monkeypatch.setenv("CMUX_TUI_TERMINAL_ID", "term_1")

    code, cmux, calls, handed = _open_from_a_terminal(tmp_path, monkeypatch, focus="exit 0")

    assert code == 0
    assert calls == ["workspace ws_row7 focus"]
    assert handed == ([] if inside else [[str(cmux), "attach"]])


def test_attach_reaches_a_cmux_server_started_with_another_runtime_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """cmux derives its socket path from the shell's environment, so an ssh
    login can look in a directory the running server does not use. Both the
    focus and the text client must reach the running one."""
    import os

    server_dir = tmp_path / "server" / f"cmux-tui-{os.getuid()}"
    server_dir.mkdir(parents=True)
    socket = server_dir / "main.sock"
    socket.touch()
    login_dir = tmp_path / "login"
    login_dir.mkdir()
    monkeypatch.delenv("CMUX_TUI_SOCKET")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(login_dir))
    monkeypatch.setenv("TMPDIR", str(tmp_path / "server"))

    code, cmux, calls, handed = _open_from_a_terminal(tmp_path, monkeypatch, focus="exit 0")

    assert code == 0
    assert calls == [f"--socket {socket} workspace ws_row7 focus"]
    assert handed == [[str(cmux), "--socket", str(socket), "attach"]]


def test_attach_from_a_tmux_pane_outside_cmux_warns_about_the_key_prefix_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """tmux and the text client share a default prefix, so the keys that leave
    the client reach the outer tmux instead."""
    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1234,0")

    code, cmux, _calls, handed = _open_from_a_terminal(tmp_path, monkeypatch, focus="exit 0")

    assert code == 0
    assert "prefix may conflict" in capsys.readouterr().err
    assert handed == [[str(cmux), "attach"]]


@pytest.mark.needs_process_table
@pytest.mark.parametrize(
    ("client_in_cmux", "in_the_pane", "shown_in_cmux"),
    [(False, True, False), (True, True, True), (False, False, True)],
    ids=["ssh-login", "cmux-tab", "cmux-tab-of-a-server-started-in-tmux"],
)
def test_attach_from_a_tmux_pane_goes_by_the_terminal_showing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client_in_cmux: bool, in_the_pane: bool, shown_in_cmux: bool
) -> None:
    """A pane inherits cmux's variable, or its absence, from whatever started
    the tmux server. The attached client's own environment says which
    terminal the operator is looking at, so here the two always disagree.

    A cmux server started from a tmux pane hands tmux's variables to its
    terminals. Those are not that pane, which shows in the terminal device,
    and there the caller's own environment is right.

    Switching the app's row can change which client tmux says was last used,
    so tmux stops answering here once cmux has been told to focus the row."""
    import os
    import pty
    import subprocess

    client_env = {k: v for k, v in os.environ.items() if k != "CMUX_TUI_TERMINAL_ID"}
    if client_in_cmux:
        client_env["CMUX_TUI_TERMINAL_ID"] = "term_client"
    else:
        monkeypatch.setenv("CMUX_TUI_TERMINAL_ID", "term_that_started_the_server")
    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1234,0")
    monkeypatch.setenv("TMUX_PANE", "%3")
    client = subprocess.Popen(
        [sys.executable, "-c", "print('up', flush=True); input()"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=client_env,
    )
    ours, theirs = pty.openpty()
    stdin = os.dup(0)
    try:
        os.dup2(theirs, 0)
        pane_tty = os.ttyname(theirs) if in_the_pane else "/dev/pts/some-other-pane"
        assert client.stdout.readline().strip() == b"up"
        tmux = tmp_path / "bin" / "tmux"
        tmux.parent.mkdir()
        tmux.write_text(
            "#!/bin/sh\n"
            f'[ -e "{tmp_path}/calls" ] && exit 1\n'
            f'case "$*" in "display-message -p "*) echo 1 {client.pid} {pane_tty} ;; *) exit 1 ;; esac\n',
            encoding="utf-8",
        )
        tmux.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmux.parent}{os.pathsep}{os.environ['PATH']}")

        code, cmux, calls, handed = _open_from_a_terminal(tmp_path, monkeypatch, focus="exit 0")
    finally:
        os.dup2(stdin, 0)
        for fd in (stdin, ours, theirs):
            os.close(fd)
        client.communicate(b"\n")

    assert code == 0
    assert calls == ["workspace ws_row7 focus"]
    assert handed == ([] if shown_in_cmux else [[str(cmux), "attach"]])


def test_attach_from_outside_cmux_shows_cmuxs_refusal_and_opens_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Without the focus the text client would open on some other row."""
    refusal = """echo '{"code": "x", "message": "the session is restoring"}' >&2; exit 3"""

    code, _cmux, _calls, handed = _open_from_a_terminal(tmp_path, monkeypatch, focus=refusal)

    assert code == 3
    assert "camp: the session is restoring" in capsys.readouterr().err
    assert handed == []


def test_attach_refuses_in_cmuxs_words_when_the_hosts_cmux_does_not_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    missing = tmp_path / "no-cmux-here"
    _host_using_cmux(tmp_path, monkeypatch, missing)

    code = _run(["attach", "w", "--group", "g"], monkeypatch)
    err = capsys.readouterr().err

    assert code == 1
    assert "cmux did not answer" in err
    assert str(missing) in err


def test_attach_json_names_the_cmux_backend_and_the_rows_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Without a terminal, `camp attach --json` on a host using cmux reports
    which backend holds the session and the row's id — what another host's
    camp needs to switch its own cmux app to the row."""
    import json

    cmux = tmp_path / "cmux"
    cmux.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  "workspace list --name g/w@h --json") echo \'[{"id": "ws_row7", "name": "g/w@h"}]\' ;;\n'
        "  *) exit 9 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    cmux.chmod(0o755)
    _host_using_cmux(tmp_path, monkeypatch, cmux)

    code = _run(["attach", "w", "--group", "g", "--json"], monkeypatch)
    answer = json.loads(capsys.readouterr().out)

    assert code == 0
    assert answer["outcome"] == "connected"
    assert answer["backend"] == "cmux"
    assert answer["tmux_session"] == "g/w@h"
    assert answer["cmux_row_id"] == "ws_row7"
