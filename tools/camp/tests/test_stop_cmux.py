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
                       "tabs": [{"content_kind": "terminal", "content_id": t} for t in row["terminals"]]}]}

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
    out = [tree(r) if "--tree" in args else {"id": r["id"], "name": r["name"]} for r in rows]
    save()
    print(json.dumps(out))
elif args[0] == "workspace" and args[2:] == ["close"]:
    if state["watch"]:
        import os
        state["watch_at_close"].append(os.path.isdir(state["watch"]))
    state["rows"] = [r for r in state["rows"] if r["id"] != args[1]]
    save()
elif args[0] == "terminal" and args[2:] == ["close", "--if-unplaced"]:
    if state.get("terminal_close_fails"):
        save()
        sys.exit(1)
    state["closed_terminals"].append(args[1])
    save()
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
             "watch_at_close": [], **flags}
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
    assert not any(c[2:3] == ["close"] or c[:1] == ["terminal"] for c in _state(state)["calls"])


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
    _cmux_host(tmp_path, _rows_with_neighbours(), terminal_close_fails=True)

    code = _stop(tmp_path, monkeypatch, tmux=_ScriptedTmux(initial=False), terminal=None)
    captured = capsys.readouterr()

    assert code == 1
    assert "terminals term_a, term_b did not end" in captured.err
    assert "stopped" not in captured.out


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
