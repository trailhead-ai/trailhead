"""`camp stop <slug>` on a host switched to cmux.

A session's cmux row is closed and its terminals ended, matched by the row's
exact name so a row with a similar name — another workspace's — is left
alone. A stop issued from inside one of the row's own terminals is refused
before anything is closed. A session still running in tmux on a switched
host is stopped in tmux, and cmux is not touched.

Driven through the real entry point (`camp.cli.dispatch.main`) against a
stand-in cmux command line that keeps its rows in a JSON file, answering
`workspace list --name` by substring — looser than an exact match, so only
camp's own exact-name check keeps a similar row safe, and ignoring `--id`
on a tree listing, so only camp's own id check reads the right row.
"""

from __future__ import annotations

import json
import os
import stat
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

from test_stop_cli import _isolated_env, _run, _wire_one_workspace  # noqa: E402
from test_stop_workspace import _ScriptedTmux  # noqa: E402

_ROW = "g/w@h"

_FAKE_CMUX = r'''
import json, sys
state_path = STATE
state = json.load(open(state_path))
args = sys.argv[1:]
state["calls"].append(args)

def save():
    json.dump(state, open(state_path, "w"))

def tree(row):
    return {"id": row["id"], "name": row["name"],
            "panes": [{"id": "pane_" + row["id"],
                       "tabs": [{"id": "tab_" + t, "content_kind": "terminal", "content_id": t}
                                for t in row["terminals"]]}]}

if state.get("unanswered"):
    save()
    sys.stderr.write('{"message": "the cmux app is not running"}')
    sys.exit(1)
if args[:2] == ["workspace", "list"]:
    rows = state["rows"]
    if "--name" in args:
        rows = [r for r in rows if args[args.index("--name") + 1] in r["name"]]
    if "--id" in args and state.get("tree_omits_rows"):
        rows = []
    if "--id" in args and state.get("tree_unreadable"):
        save()
        sys.exit(1)
    # `--id` is not applied: every row comes back, so only camp's own id
    # check keeps another row's terminals out of the session's.
    if "--id" in args and state["opens_during_stop"]:
        opened = state["opens_during_stop"].pop(0)
        if opened:
            next(r for r in rows if r["id"] == args[args.index("--id") + 1])["terminals"].append(opened)
    out = [tree(r) if "--tree" in args else {"id": r["id"], "name": r["name"]} for r in rows]
    save()
    print(json.dumps(out))
elif args[0] == "workspace" and args[2:] == ["close"]:
    if state.get("row_close_fails"):
        save()
        sys.stderr.write('{"message": "the row is busy"}')
        sys.exit(1)
    if state["watch"]:
        import os
        state["watch_at_close"].append(os.path.isdir(state["watch"]))
    # As cmux does, closing a row leaves its terminals running with no tab.
    state["tabless"] += [t for r in state["rows"] if r["id"] == args[1] for t in r["terminals"]]
    state["rows"] = [r for r in state["rows"] if r["id"] != args[1]]
    save()
elif args[0] == "tab" and args[2:] == ["close"]:
    for row in state["rows"]:
        for t in [t for t in row["terminals"] if "tab_" + t == args[1]]:
            row["terminals"].remove(t)
            state["tabless"].append(t)
    save()
elif args[0] == "terminal" and args[2:] == ["close", "--if-unplaced"]:
    if args[1] in state["refuse_to_end"] or args[1] not in state["tabless"]:
        save()
        sys.stderr.write('{"message": "the terminal is marked keep"}')
        sys.exit(1)
    state["tabless"].remove(args[1])
    state["closed_terminals"].append(args[1])
    save()
    if args[1] in state["hangs_up"]:
        import os, signal
        os.kill(state["hangs_up"][args[1]], signal.SIGHUP)
elif args[:2] == ["terminal", "list"]:
    save()
    if "terminal_list_answer" in state:
        print(state["terminal_list_answer"])
        sys.exit(0 if state["terminal_list_answer"] is not None else 1)
    placed = [t for r in state["rows"] for t in r["terminals"]]
    print(json.dumps(
        [{"id": t, "lifecycle": "exited" if t in state["exited"] else "running"}
         for t in placed + state["tabless"]]
        + [{"id": t, "lifecycle": "exited"} for t in state["closed_terminals"]]))
elif args[0] == "terminal" and args[2:4] == ["process", "show"]:
    save()
    if args[1] in state["no_process"]:
        sys.stderr.write('{"message": "terminal has no live child process"}')
        sys.exit(1)
    if state.get("process_unanswered") or args[1] in state["exited"]:
        sys.stderr.write('{"message": "no answer about the process"}')
        sys.exit(1)
    print(json.dumps({"pid": state["pids"].get(args[1], 900001), "argv": ["sh"], "children": []}))
else:
    save()
    sys.exit(9)
'''


def _cmux_host(
    tmp_path: Path, rows: list[dict], *, config_dir: Path | None = None, watch: Path | None = None, **flags
) -> Path:
    """Declare this host `h`, switched to cmux, whose server holds *rows*;
    returns the stand-in's state file. Each row close records, under
    ``watch_at_close``, whether *watch* still existed then."""
    state = tmp_path / "cmux-state.json"
    state.write_text(
        json.dumps(
            {"rows": rows, "calls": [], "closed_terminals": [], "watch": str(watch) if watch else None,
             "watch_at_close": [], "tabless": [], "refuse_to_end": [], "exited": [], "no_process": [],
             "opens_during_stop": [], "hangs_up": {}, "pids": {}, **flags}
        ),
        encoding="utf-8",
    )
    cmux = tmp_path / "cmux"
    cmux.write_text(f"#!{sys.executable}\nSTATE = {str(state)!r}\n{_FAKE_CMUX}", encoding="utf-8")
    cmux.chmod(cmux.stat().st_mode | stat.S_IEXEC)
    (config_dir or tmp_path / "config").mkdir(parents=True, exist_ok=True)
    ((config_dir or tmp_path / "config") / "hosts.toml").write_text(
        f'self_name = "h"\nsession_backend = "cmux"\ncmux_bin = "{cmux}"\n', encoding="utf-8"
    )
    return state


def _rows_with_neighbours() -> list[dict]:
    """The session's row, and rows whose names a loose match would take for it."""
    return [
        {"id": "ws_other", "name": "g/w@h (old)", "terminals": ["term_other"]},
        {"id": "ws_target", "name": _ROW, "terminals": ["term_a", "term_b"]},
        {"id": "ws_other2", "name": "g/w@h2", "terminals": ["term_other2"]},
    ]


def _state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _change(path: Path, change) -> None:
    state = _state(path)
    change(state)
    path.write_text(json.dumps(state), encoding="utf-8")


def _closes(path: Path) -> list[list[str]]:
    """Every call that asked cmux to close a row or a terminal."""
    return [c for c in _state(path)["calls"] if c[2:3] == ["close"]]


def _proc(pid: int, ppid: int, comm: str = "sh"):
    from camp.launch.workspace_processes import Proc

    return Proc(pid=pid, ppid=ppid, uid=os.getuid(), started="0", comm=comm, argv=(comm,), cwd=None)


def _process_table(monkeypatch: pytest.MonkeyPatch, *procs, me_under: int = 1) -> None:
    """The machine runs *procs* and this process, a child of *me_under*."""
    from camp.launch import workspace_processes

    table = [*procs, _proc(os.getpid(), me_under, "python")]
    monkeypatch.setattr(workspace_processes, "read_table", lambda **kw: table)


@pytest.fixture(autouse=True)
def _outside_every_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The caller descends from no cmux terminal unless a test says so."""
    _process_table(monkeypatch)


class _TmuxShownBy(_ScriptedTmux):
    """A tmux without the workspace's session, whose sessions holding the
    caller are shown by the client processes *clients* (None: no answer)."""

    def __init__(self, clients: list[int] | None) -> None:
        super().__init__(initial=False)
        self._clients = clients

    def clients_showing(self, pids):
        return self._clients


def _stop(tmp_path, monkeypatch, *, tmux, terminal: str | None, json_out: bool = False) -> int:
    _wire_one_workspace(monkeypatch, tmp_path=tmp_path, tmux=tmux, slug="w")
    if terminal is None:
        monkeypatch.delenv("CMUX_TUI_TERMINAL_ID", raising=False)
    else:
        monkeypatch.setenv("CMUX_TUI_TERMINAL_ID", terminal)
    argv = ["stop", "w", "--group", "g"] + (["--json"] if json_out else [])
    return _run(argv, monkeypatch)


def test_stop_closes_exactly_the_sessions_row_and_ends_its_terminals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours())

    # Run from a terminal of a neighbouring row: not one of the session's own.
    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal="term_other")
    out = capsys.readouterr().out

    after = _state(state)
    assert code == 0
    assert out.splitlines()[-1] == f"stopped {_ROW}"
    assert [r["name"] for r in after["rows"]] == ["g/w@h (old)", "g/w@h2"]
    assert after["closed_terminals"] == ["term_a", "term_b"]


def test_stop_json_reports_the_row_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    _cmux_host(tmp_path, _rows_with_neighbours())

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None, json_out=True)
    answer = json.loads(capsys.readouterr().out)

    assert code == 0
    assert (answer["outcome"], answer["tmux_session"]) == ("stopped", _ROW)


def test_a_session_with_no_row_is_not_running_and_nothing_is_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    rows = [r for r in _rows_with_neighbours() if r["name"] != _ROW]
    state = _cmux_host(tmp_path, rows)

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)

    assert code == 0
    assert capsys.readouterr().out.splitlines() == [f"not running {_ROW}"]
    assert len(_state(state)["rows"]) == 2


def test_stop_from_inside_one_of_the_sessions_own_terminals_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours())

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal="term_b")
    err = capsys.readouterr().err

    after = _state(state)
    assert code == 1
    assert f"from inside one of {_ROW}'s own terminals" in err
    assert len(after["rows"]) == 3
    assert after["closed_terminals"] == []


@pytest.mark.parametrize("terminal", [None, "term_other"], ids=["unset", "another-rows"])
@pytest.mark.parametrize("through_tmux", [False, True], ids=["directly", "through-a-tmux-client"])
def test_stop_from_inside_is_refused_whatever_the_environment_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, terminal, through_tmux
) -> None:
    """The caller descends from the process term_b runs, or runs in a tmux
    pane whose session a client in term_b shows; the variable is missing or
    names a terminal elsewhere."""
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours(), pids={"term_b": 5002})
    if through_tmux:
        _process_table(monkeypatch, _proc(5002, 1), _proc(5010, 5002, "tmux: client"),
                       _proc(6000, 1, "tmux: server"), _proc(6001, 6000), me_under=6001)
        tmux = _TmuxShownBy([5010])
    else:
        _process_table(monkeypatch, _proc(5002, 1), _proc(5003, 5002), me_under=5003)
        tmux = _ScriptedTmux(initial=False)

    code = _stop(tmp_path, monkeypatch, tmux=tmux, terminal=terminal)
    err = capsys.readouterr().err

    assert code == 1
    assert f"from inside one of {_ROW}'s own terminals" in err
    assert not _closes(state)


def test_a_caller_in_tmux_shown_by_no_terminal_of_the_row_may_stop_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    _cmux_host(tmp_path, _rows_with_neighbours(), pids={"term_b": 5002})
    _process_table(monkeypatch, _proc(5002, 1), _proc(7000, 1, "tmux: client"),
                   _proc(6000, 1, "tmux: server"), _proc(6001, 6000), me_under=6001)

    code = _stop(tmp_path, monkeypatch, tmux=_TmuxShownBy([7000]), terminal=None)

    assert code == 0, capsys.readouterr().err


@pytest.mark.parametrize("unknown", ["process-table", "terminal-process", "tmux-clients", "tmux-in-tmux"])
def test_a_stop_that_cannot_tell_whether_it_runs_inside_is_refused_and_closes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, unknown
) -> None:
    from camp.launch import workspace_processes

    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours(), process_unanswered=unknown == "terminal-process")
    tmux = _ScriptedTmux(initial=False)
    if unknown == "process-table":
        def unreadable(**kw):
            raise workspace_processes.ProcessTableUnreadable("no table here")

        monkeypatch.setattr(workspace_processes, "read_table", unreadable)
    elif unknown == "tmux-clients":
        _process_table(monkeypatch, _proc(6000, 1, "tmux: server"), me_under=6000)
        tmux = _TmuxShownBy(None)
    elif unknown == "tmux-in-tmux":
        _process_table(monkeypatch, _proc(6000, 1, "tmux: server"), _proc(7000, 1, "tmux: server"),
                       _proc(7001, 7000, "tmux: client"), me_under=6000)
        tmux = _TmuxShownBy([7001])

    code = _stop(tmp_path, monkeypatch, tmux=tmux, terminal=None)

    assert code == 1
    assert "cannot tell whether it runs inside" in capsys.readouterr().err
    assert not _closes(state)


@pytest.mark.parametrize("gone", ["exited", "no_process"])
def test_a_terminal_whose_process_already_exited_does_not_block_the_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, gone
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    _cmux_host(tmp_path, _rows_with_neighbours(), **{gone: ["term_a"]})

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)

    assert code == 0, capsys.readouterr().err


@pytest.mark.parametrize(
    ("flags", "terminal"),
    [
        ({"unanswered": True}, None),
        # A row whose terminals cannot be read might hold the caller, and its
        # terminals could not be ended: refused, never read as "not inside".
        ({"tree_unreadable": True}, None),
        ({"tree_unreadable": True}, "term_other"),
        # A listing that holds no such row is not "a row with no terminals".
        ({"tree_omits_rows": True}, None),
    ],
    ids=["cmux-does-not-answer", "row-terminals-unreadable", "row-terminals-unreadable-from-a-cmux-terminal",
         "row-absent-from-its-terminal-listing"],
)
def test_a_stop_cmux_cannot_settle_is_refused_and_closes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, flags, terminal
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours(), **flags)

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=terminal)
    err = capsys.readouterr().err

    assert code == 1
    assert f"cmux could not settle the stop of {_ROW}" in err
    assert not _closes(state)


def test_a_terminal_opened_during_the_stop_is_not_left_running_behind_a_reported_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours(), opens_during_stop=[None, "term_new"])

    assert _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None) == 1
    assert "opened in the row during the stop" in capsys.readouterr().err
    assert not _closes(state)

    assert _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None) == 0
    assert "term_new" in _state(state)["closed_terminals"]


def test_two_rows_carrying_the_sessions_name_are_refused_and_neither_is_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    rows = _rows_with_neighbours() + [{"id": "ws_twin", "name": _ROW, "terminals": ["term_twin"]}]
    state = _cmux_host(tmp_path, rows)

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)

    assert code == 1
    assert f"2 cmux rows are named {_ROW}" in capsys.readouterr().err
    assert len(_state(state)["rows"]) == 4


def test_a_terminal_that_does_not_end_is_reported_never_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    _cmux_host(tmp_path, _rows_with_neighbours(), refuse_to_end=["term_a", "term_b"])

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)
    captured = capsys.readouterr()

    assert code == 1
    assert "terminals term_a, term_b did not end" in captured.err
    assert "the terminal is marked keep" in captured.err
    assert "stopped" not in captured.out


@pytest.mark.parametrize("reopened", [False, True], ids=["row-gone", "row-opened-again"])
def test_a_rerun_tries_the_terminals_that_did_not_end_until_they_have(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, reopened
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours(), refuse_to_end=["term_b"])

    def stop() -> tuple[int, str, str]:
        code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    assert stop()[0] == 1
    if reopened:
        _change(state, lambda s: s["rows"].append({"id": "ws_new", "name": _ROW, "terminals": ["term_c"]}))

    code, out, err = stop()
    assert code == 1
    assert "term_b did not end" in err
    assert out == ""

    _change(state, lambda s: s.update(refuse_to_end=[]))
    code, out, err = stop()
    assert (code, out.splitlines()) == (0, [f"stopped {_ROW}"]), err
    assert _state(state)["closed_terminals"] == ["term_a"] + (["term_c"] if reopened else []) + ["term_b"]

    assert stop()[:2] == (0, f"not running {_ROW}\n")


def test_a_rerun_from_inside_a_terminal_a_first_stop_left_running_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours(), refuse_to_end=["term_b"], pids={"term_b": 5002})
    assert _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None) == 1
    _change(state, lambda s: s.update(refuse_to_end=[]))
    _process_table(monkeypatch, _proc(5002, 1), me_under=5002)

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)

    assert code == 1
    assert "own terminals" in capsys.readouterr().err
    assert _state(state)["tabless"] == ["term_b"]


@pytest.mark.parametrize("answer", [None, ""], ids=["no-answer", "empty-answer"])
def test_a_stop_cmux_does_not_confirm_is_not_reported_stopped_and_a_rerun_finishes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, answer
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours(), terminal_list_answer=answer)

    assert _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None) == 1
    assert "stopped" not in capsys.readouterr().out

    _change(state, lambda s: s.pop("terminal_list_answer"))
    assert _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None) == 0


@pytest.mark.parametrize("broken", ["unreadable", "a-pipe", "unwritable"])
def test_a_stop_that_cannot_keep_track_of_its_terminals_closes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, broken
) -> None:
    from camp.launch.cmux_leftovers import leftovers_path

    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours())
    ws = _wire_one_workspace(monkeypatch, tmp_path=tmp_path, tmux=None, slug="w")
    if broken == "unreadable":
        leftovers_path(ws).write_text("{", encoding="utf-8")
    elif broken == "a-pipe":
        os.mkfifo(leftovers_path(ws))
    else:
        ws.chmod(0o500)

    try:
        code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)
    finally:
        ws.chmod(0o700)

    assert code == 1
    assert str(leftovers_path(ws)) in capsys.readouterr().err
    assert not _closes(state)


@pytest.mark.parametrize(
    ("tmux_installed", "hosts_toml", "expected"),
    [
        (True, None, "tmux did not answer for"),
        (False, None, None),
        (True, "session_backend = [\n", "cannot tell which backend holds"),
    ],
    ids=["tmux-installed-and-silent", "no-tmux-installed", "hosts-toml-unreadable"],
)
def test_a_stop_that_cannot_tell_where_the_session_lives_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture,
    tmux_installed, hosts_toml, expected,
) -> None:
    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours())
    if hosts_toml is not None:
        (tmp_path / "config" / "hosts.toml").write_text(hosts_toml, encoding="utf-8")
    path_dir = tmp_path / "path"
    path_dir.mkdir()
    if tmux_installed:
        (path_dir / "tmux").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (path_dir / "tmux").chmod(0o755)
    monkeypatch.setenv("PATH", str(path_dir))
    tmux = _ScriptedTmux(initial=None if hosts_toml is None else False)

    code = _stop(tmp_path, monkeypatch, tmux=tmux, terminal=None)
    err = capsys.readouterr().err

    if expected is None:
        # With no tmux on the host, no session can be running there: the row is stopped.
        assert code == 0, err
        assert len(_state(state)["rows"]) == 2
    else:
        assert code == 1
        assert expected in err
        assert len(_state(state)["rows"]) == 3


def test_a_session_still_running_in_tmux_on_a_switched_host_is_stopped_in_tmux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from camp.launch.naming import workspace_session_name

    _isolated_env(tmp_path, monkeypatch)
    state = _cmux_host(tmp_path, _rows_with_neighbours())
    tmux = _ScriptedTmux(initial=True, poll_sequence=(False,))

    code = _stop(tmp_path, monkeypatch, tmux=tmux, terminal=None)

    session = workspace_session_name("g", "w")
    assert code == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"stopped {session}"
    assert tmux.killed == [session]
    assert len(_state(state)["rows"]) == 3
