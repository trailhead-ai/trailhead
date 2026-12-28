"""On a host switched to cmux, a cmux that does not answer is a refusal in
cmux's own words, never a traceback or a hang — the failure an operator meets
when the host's cmux server is not running or ``cmux_bin`` names nothing."""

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


def test_attach_refuses_in_cmuxs_words_when_the_hosts_cmux_does_not_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    from camp.group.manifest import workspace_dir

    config_dir = tmp_path / "config"
    (config_dir / "groups").mkdir(parents=True)
    missing = tmp_path / "no-cmux-here"
    (config_dir / "hosts.toml").write_text(
        f'self_name = "h"\nsession_backend = "cmux"\ncmux_bin = "{missing}"\n', encoding="utf-8"
    )
    (config_dir / "groups" / "g.toml").write_text(
        '[group]\nname = "g"\n\n[[members]]\nname = "m"\nrepo_root = "/tmp/x"\n', encoding="utf-8"
    )
    monkeypatch.setenv("CAMP_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("CAMP_STATE_DIR", str(tmp_path / "state"))
    ws_dir = workspace_dir("g", "w", env={"CAMP_STATE_DIR": str(tmp_path / "state")})
    ws_dir.mkdir(parents=True)
    _wire_group_listing(monkeypatch, ws_dir=ws_dir, slug="w")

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

    from camp.group.manifest import workspace_dir

    config_dir = tmp_path / "config"
    (config_dir / "groups").mkdir(parents=True)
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
    (config_dir / "hosts.toml").write_text(
        f'self_name = "h"\nsession_backend = "cmux"\ncmux_bin = "{cmux}"\n', encoding="utf-8"
    )
    (config_dir / "groups" / "g.toml").write_text(
        '[group]\nname = "g"\n\n[[members]]\nname = "m"\nrepo_root = "/tmp/x"\n', encoding="utf-8"
    )
    monkeypatch.setenv("CAMP_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("CAMP_STATE_DIR", str(tmp_path / "state"))
    ws_dir = workspace_dir("g", "w", env={"CAMP_STATE_DIR": str(tmp_path / "state")})
    ws_dir.mkdir(parents=True)
    _wire_group_listing(monkeypatch, ws_dir=ws_dir, slug="w")

    code = _run(["attach", "w", "--group", "g", "--json"], monkeypatch)
    answer = json.loads(capsys.readouterr().out)

    assert code == 0
    assert answer["outcome"] == "connected"
    assert answer["backend"] == "cmux"
    assert answer["tmux_session"] == "g/w@h"
    assert answer["cmux_row_id"] == "ws_row7"
