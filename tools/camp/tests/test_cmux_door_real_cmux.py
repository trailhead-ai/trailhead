"""Real-cmux end-to-end proof: on a host whose hosts.toml names
``session_backend = "cmux"``, `camp attach` and `camp new` open a workspace's
session as one cmux workspace (one sidebar row) in that host's own cmux
server.

Drives a REAL cmux server: a headless ``cmux daemon start`` on a throwaway
socket, never the operator's own app. The host's ``cmux_bin`` points at a thin
wrapper that records every argv camp sends and then runs the real cmux
against that socket, so the record shows exactly what camp asked cmux to do
(no command that moves a row). The server is started from an environment
carrying a parent Claude session's marker and a different account — what a
cmux server started from inside an agent session would hand its terminals —
so each terminal's own environment, dumped by the terminal itself, shows the
session's scrub and account binding were applied.

The group listing (`cmd_ls_group`) is faked exactly as the real-tmux door tests
fake it; nothing about cmux is.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
_TESTS_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from camp.host.config import default_cmux_bin  # noqa: E402
from camp.launch.stop import SessionListing  # noqa: E402
from camp.provision.lifecycle import cmd_ls_group as _real_cmd_ls_group  # noqa: E402

from test_one_door_real_tmux import _CLAUDE_STUB, _wire_group_listing  # noqa: E402
from test_stop_cli import _run  # noqa: E402


def _find_real_cmux() -> str | None:
    """The real cmux binary, captured at import time (before the suite
    sandboxes HOME)."""
    candidate = default_cmux_bin(dict(os.environ))
    return candidate if os.access(candidate, os.X_OK) else None


_REAL_CMUX = _find_real_cmux()

pytestmark = [pytest.mark.needs_unix_socket, pytest.mark.needs_cmux]

_GROUP = "cmuxdoor"
_SLUG = "camp-cli"
_HOST = "testhost"
_ROW = f"{_GROUP}/{_SLUG}@{_HOST}"

#: Every cmux verb or flag that would move, place, group or pin a row.
_MOVING_WORDS = frozenset(
    {"move", "place", "group", "pin", "unpin", "--top", "--index", "--focus", "dock-left"}
)


def _clean_environ() -> dict[str, str]:
    """This process's environment without any cmux routing, so nothing the
    test starts can reach the operator's own cmux app."""
    return {k: v for k, v in os.environ.items() if not k.startswith("CMUX")}


class _CmuxServer:
    """One throwaway headless cmux server, a camp config naming it as this
    host's backend, and a group config with an optional [launch] block."""

    def __init__(self, tmp_path: Path, *, launch_block: str = "") -> None:
        # A short directory: a Unix socket path has a small length limit.
        self.dir = Path(tempfile.mkdtemp(prefix="cmx", dir="/tmp"))
        self.sock = str(self.dir / "s.sock")
        self.log = tmp_path / "cmux-calls.jsonl"

        server_env = _clean_environ()
        server_env["CLAUDECODE"] = "1"
        server_env["CLAUDE_CONFIG_DIR"] = str(tmp_path / "someone-elses-account")
        self.proc = subprocess.Popen(
            [_REAL_CMUX, "daemon", "start", "--session", f"camptest{os.getpid()}{id(self)}",
             "--socket", self.sock, "--state", str(self.dir / "state"), "--headless"],
            env=server_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = time.monotonic() + 20
        while self.call("workspace", "list", "--json").returncode != 0:
            if time.monotonic() > deadline or self.proc.poll() is not None:
                self.stop()
                raise RuntimeError("the throwaway cmux server did not come up")
            time.sleep(0.1)

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        wrapper = bin_dir / "cmux"
        wrapper.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            f"with open({str(self.log)!r}, 'a') as f: f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            f"os.execv({_REAL_CMUX!r}, [{_REAL_CMUX!r}, '--socket', {self.sock!r}, *sys.argv[1:]])\n",
            encoding="utf-8",
        )
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
        claude_stub = bin_dir / "claude"
        claude_stub.write_text(_CLAUDE_STUB, encoding="utf-8")
        claude_stub.chmod(claude_stub.stat().st_mode | stat.S_IEXEC)

        home = tmp_path / "home"
        home.mkdir()
        config_dir = tmp_path / "config"
        groups_dir = config_dir / "groups"
        groups_dir.mkdir(parents=True)
        (config_dir / "hosts.toml").write_text(
            f'self_name = "{_HOST}"\nsession_backend = "cmux"\ncmux_bin = "{wrapper}"\n',
            encoding="utf-8",
        )
        (groups_dir / f"{_GROUP}.toml").write_text(
            f'[group]\nname = "{_GROUP}"\n\n'
            '[[members]]\nname = "m"\nrepo_root = "/tmp/camp-cmux-door-fake-repo"\n\n'
            f"{launch_block}",
            encoding="utf-8",
        )
        venv_bin = Path(sys.executable).resolve().parent
        self.env = {
            "HOME": str(home),
            "PATH": os.pathsep.join([str(bin_dir), str(venv_bin), "/usr/bin", "/bin"]),
            "CAMP_CONFIG_DIR": str(config_dir),
            "CAMP_STATE_DIR": str(tmp_path / "state"),
            "SHELL": "/bin/sh",
        }

    def call(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [_REAL_CMUX, "--socket", self.sock, *args],
            capture_output=True, text=True, timeout=15, env=_clean_environ(),
        )

    def rows(self) -> list[dict]:
        done = self.call("workspace", "list", "--tree", "--json")
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def workspace_dir(self) -> Path:
        from camp.group.manifest import workspace_dir

        return workspace_dir(_GROUP, _SLUG, env=self.env)

    def stop(self) -> None:
        self.call("daemon", "stop", "--force", "--end-terminals")
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


@pytest.fixture
def make_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    servers: list[_CmuxServer] = []

    def _make(**kw) -> _CmuxServer:
        for key in [k for k in os.environ if k.startswith("CMUX")]:
            monkeypatch.delenv(key)
        srv = _CmuxServer(tmp_path, **kw)
        servers.append(srv)
        for key, value in srv.env.items():
            monkeypatch.setenv(key, value)
        # camp itself runs from inside a parent agent session on another account.
        monkeypatch.setenv("CLAUDECODE", "1")
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "someone-elses-account"))
        ws_dir = srv.workspace_dir()
        ws_dir.mkdir(parents=True)
        _wire_group_listing(monkeypatch, ws_dir=ws_dir, slug=_SLUG)
        return srv

    yield _make
    for srv in servers:
        srv.stop()


def _camp_rows(server: _CmuxServer) -> list[dict]:
    return [r for r in server.rows() if r["name"].startswith(f"{_GROUP}/")]


def _terminal_environment(server: _CmuxServer, tmp_path: Path, terminal: str) -> dict[str, str]:
    """Have the terminal dump its own environment, and read it back."""
    dump = tmp_path / "terminal-env.txt"
    command = f"env > {dump}.tmp && mv {dump}.tmp {dump}"
    done = server.call("terminal", terminal, "send", "--text", command, "--wait", "none")
    assert done.returncode == 0, done.stderr
    deadline = time.monotonic() + 15
    while not dump.exists():
        assert time.monotonic() < deadline, "the terminal never dumped its environment"
        time.sleep(0.05)
    lines = dump.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


@pytest.mark.parametrize("verb", ["attach", "new"])
def test_opening_a_session_on_a_cmux_host_creates_one_named_row_with_one_terminal_in_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server, verb: str
) -> None:
    server = make_server()
    ws_dir = server.workspace_dir()
    if verb == "new":
        # `camp new` re-enters an existing workspace without re-provisioning.
        from camp.group.manifest import manifest_path_for

        manifest_path_for(_GROUP, _SLUG, env=server.env).write_text("{}", encoding="utf-8")

    code = _run([verb, _SLUG, "--group", _GROUP], monkeypatch)
    captured = capsys.readouterr()

    assert code == 0, captured.err
    assert f"created {_ROW}" in captured.out + captured.err
    rows = _camp_rows(server)
    assert [r["name"] for r in rows] == [_ROW]
    tabs = [tab for pane in rows[0]["panes"] for tab in pane["tabs"]]
    assert len(tabs) == 1 and tabs[0]["content_kind"] == "terminal"
    assert Path(tabs[0]["cwd"]).resolve() == ws_dir.resolve()


def test_a_cmux_sessions_terminal_carries_the_groups_account_and_keeps_cmuxs_own_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    """Only a declared account is checked: cmux already drops the scrubbed
    Claude variables (CLAUDECODE, CLAUDE_CONFIG_DIR) from what its own
    terminals inherit, so their absence says nothing about camp's scrub."""
    account_dir = str(tmp_path / "acct-a")
    server = make_server(launch_block=f'[launch]\naccount = "{account_dir}"\n')

    assert _run(["attach", _SLUG, "--group", _GROUP], monkeypatch) == 0, capsys.readouterr().err

    terminal = _camp_rows(server)[0]["panes"][0]["tabs"][0]["content_id"]
    env = _terminal_environment(server, tmp_path, terminal)
    assert env.get("CLAUDE_CONFIG_DIR") == account_dir
    assert env.get("CMUX_TUI_TERMINAL_ID") == terminal, "cmux's own variables must reach the terminal"


def test_windows_recorded_under_tmux_are_not_rebuilt_and_the_record_is_left_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    from camp.group.window_record import WindowEntry, window_record_path_for, write_window_record

    server = make_server()
    ws_dir = server.workspace_dir()
    (ws_dir / "member-a").mkdir()
    record = window_record_path_for(ws_dir)
    write_window_record(
        record,
        [
            WindowEntry(window_id="@300", name="one", cwd=".", command_line="sh"),
            WindowEntry(window_id="@301", name="two", cwd="member-a", command_line="sh"),
        ],
    )
    before = record.read_bytes()

    assert _run(["attach", _SLUG, "--group", _GROUP], monkeypatch) == 0, capsys.readouterr().err

    rows = _camp_rows(server)
    assert [r["name"] for r in rows] == [_ROW]
    assert sum(len(pane["tabs"]) for pane in rows[0]["panes"]) == 1
    assert record.read_bytes() == before


def test_attaching_from_a_cmux_terminal_switches_to_the_row_and_never_moves_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    server = make_server()
    other = json.loads(server.call("workspace", "create", "--name", "elsewhere", "--json").stdout)
    other_id = other["value"]["workspace_id"]

    class _TTY:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", _TTY())
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setenv("CMUX_TUI_TERMINAL_ID", "term_the_operators_own")

    def focused() -> str:
        return next(r["name"] for r in server.rows() if r["focused"])

    for expected in ("created", "connected"):
        assert server.call("workspace", other_id, "focus").returncode == 0
        assert focused() == "elsewhere"

        code = _run(["attach", _SLUG, "--group", _GROUP], monkeypatch)
        captured = capsys.readouterr()

        assert code == 0, captured.err
        assert f"{expected} {_ROW}" in captured.out
        assert focused() == _ROW
        assert [r["name"] for r in _camp_rows(server)] == [_ROW]

    sent = [word for argv in server.calls() for word in argv]
    assert "focus" in sent
    assert not _MOVING_WORDS.intersection(sent), server.calls()


class _NoTmuxSessions:
    def list_sessions(self) -> SessionListing:
        return SessionListing(sessions=())


def test_a_row_the_operator_closed_lists_as_not_running_and_reopens_as_a_fresh_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    from camp.group.manifest import manifest_path_for

    server = make_server()
    manifest_path_for(_GROUP, _SLUG, env=server.env).write_text(
        json.dumps({"schema_version": 1, "group": _GROUP, "slug": _SLUG, "members": []}), encoding="utf-8"
    )

    def listed() -> dict:
        listing = _real_cmd_ls_group({"group": {"name": _GROUP}}, env=server.env, tmux=_NoTmuxSessions())
        (entry,) = listing.entries
        return {k: entry[k] for k in ("state", "tmux_session", "backend")}

    assert _run(["attach", _SLUG, "--group", _GROUP], monkeypatch) == 0, capsys.readouterr().err
    (first,) = _camp_rows(server)
    assert listed() == {"state": "running", "tmux_session": _ROW, "backend": "cmux"}

    assert server.call("workspace", first["id"], "close").returncode == 0
    assert listed() == {"state": "none", "tmux_session": _ROW, "backend": "cmux"}

    code = _run(["attach", _SLUG, "--group", _GROUP], monkeypatch)
    captured = capsys.readouterr()

    assert code == 0, captured.err
    assert f"created {_ROW}" in captured.out + captured.err
    (second,) = _camp_rows(server)
    assert second["id"] != first["id"]
    assert sum(len(pane["tabs"]) for pane in second["panes"]) == 1
    assert listed()["state"] == "running"


def test_stopping_a_cmux_session_closes_its_row_ends_its_terminals_and_spares_a_similar_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    server = make_server()
    assert _run(["attach", _SLUG, "--group", _GROUP], monkeypatch) == 0, capsys.readouterr().err
    (row,) = _camp_rows(server)
    terminals = [tab["content_id"] for pane in row["panes"] for tab in pane["tabs"]]
    near = server.call("workspace", "create", "--name", f"{_ROW}2", "--cwd", str(tmp_path), "--json")
    assert near.returncode == 0, near.stderr
    capsys.readouterr()

    code = _run(["stop", _SLUG, "--group", _GROUP], monkeypatch)
    captured = capsys.readouterr()

    assert code == 0, captured.err
    assert captured.out.splitlines()[-1] == f"stopped {_ROW}"
    assert [r["name"] for r in _camp_rows(server)] == [f"{_ROW}2"]
    listed = server.call("terminal", "list", "--json")
    assert listed.returncode == 0, listed.stderr
    assert terminals and not any(t in listed.stdout for t in terminals)


@pytest.mark.needs_process_table
def test_a_process_started_in_a_sessions_terminal_is_found_inside_it_without_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    from camp.host.config import session_backend
    from camp.launch.cmux import Cmux
    from camp.launch.stop_workspace import RefusedInsideSession, stop_cmux_session
    from camp.launch.workspace_processes import caller_lineage, read_table

    server = make_server()
    assert _run(["attach", _SLUG, "--group", _GROUP], monkeypatch) == 0, capsys.readouterr().err
    terminal = _camp_rows(server)[0]["panes"][0]["tabs"][0]["content_id"]
    pid_file = tmp_path / "pid"
    command = f"sh -c 'echo $$ > {pid_file}.tmp; mv {pid_file}.tmp {pid_file}; sleep 60; :'"
    assert server.call("terminal", terminal, "send", "--text", command, "--wait", "none").returncode == 0
    deadline = time.monotonic() + 15
    while not pid_file.exists():
        assert time.monotonic() < deadline, "the terminal never ran the command"
        time.sleep(0.05)

    outcome = stop_cmux_session(
        _GROUP, _SLUG, _ROW,
        workspace_dir=server.workspace_dir(),
        cmux=Cmux(session_backend(server.env).cmux_bin),
        caller_terminal=None,
        caller_lineage=lambda: caller_lineage(read_table(), int(pid_file.read_text())),
    )

    assert isinstance(outcome, RefusedInsideSession), outcome
    assert outcome.own_terminals == (terminal,)
    assert len(_camp_rows(server)) == 1


@pytest.mark.needs_process_table
def test_a_terminal_cmux_would_not_end_is_ended_by_a_later_stop(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    server = make_server()
    assert _run(["attach", _SLUG, "--group", _GROUP], monkeypatch) == 0, capsys.readouterr().err
    terminal = _camp_rows(server)[0]["panes"][0]["tabs"][0]["content_id"]
    assert server.call("terminal", terminal, "keep", "on").returncode == 0

    assert _run(["stop", _SLUG, "--group", _GROUP], monkeypatch) == 1
    assert terminal in capsys.readouterr().err
    assert _camp_rows(server) == []

    assert server.call("terminal", terminal, "keep", "off").returncode == 0
    assert _run(["stop", _SLUG, "--group", _GROUP], monkeypatch) == 0, capsys.readouterr().err
    listed = json.loads(server.call("terminal", "list", "--json").stdout)
    assert not [t for t in listed if t["id"] == terminal and t["lifecycle"] != "exited"]


_REAL_TMUX = shutil.which("tmux")


@pytest.mark.needs_tmux
@pytest.mark.skipif(_REAL_TMUX is None, reason="no tmux binary on PATH")
def test_a_session_still_running_in_tmux_on_a_switched_host_is_opened_and_stopped_in_tmux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, make_server
) -> None:
    from camp.launch.naming import workspace_session_name

    server = make_server()
    sock = f"camp_cmux_door_{os.getpid()}"
    wrapper = tmp_path / "bin" / "tmux"
    wrapper.write_text(
        "#!/usr/bin/env python3\nimport os, sys\n"
        f"os.execv({_REAL_TMUX!r}, [{_REAL_TMUX!r}, '-L', {sock!r}, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    session = workspace_session_name(_GROUP, _SLUG)
    subprocess.run([_REAL_TMUX, "-L", sock, "new-session", "-d", "-s", session], check=True, timeout=10)
    try:
        code = _run(["attach", _SLUG, "--group", _GROUP], monkeypatch)
        captured = capsys.readouterr()
        stop_code = _run(["stop", _SLUG, "--group", _GROUP], monkeypatch)
        stopped = capsys.readouterr()
        still_there = subprocess.run(
            [_REAL_TMUX, "-L", sock, "has-session", "-t", f"={session}"], capture_output=True, timeout=10
        )
    finally:
        subprocess.run([_REAL_TMUX, "-L", sock, "kill-server"], capture_output=True, timeout=10)

    assert code == 0, captured.err
    assert f"connected {session}" in captured.out
    assert stop_code == 0, stopped.err
    assert stopped.out.splitlines()[-1] == f"stopped {session}"
    assert still_there.returncode != 0
    assert _camp_rows(server) == []
