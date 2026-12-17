"""`camp list` on a host switched to cmux reports each workspace's session
from the backend it lives in: a session still running in tmux from tmux, and
otherwise the host's cmux row named exactly ``<group>/<slug>@<host>``.

Driven through the real `cli/camp` binary with ``camp list -ag --json`` — the
listing docket and the picker read — against a stand-in cmux command line that
answers ``workspace list --tree --json`` the way a real cmux server does, so
it runs on a host with no cmux installed.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
_CLI_CAMP = _PLUGIN_DIR / "cli" / "camp"
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

from camp.launch.naming import workspace_session_name  # noqa: E402

_GROUP = "g"
_HOST = "h"


def _row(name: str, *tabs_per_pane: int) -> dict:
    """One row in cmux's ``workspace list --tree --json`` shape."""
    return {
        "id": f"ws_{abs(hash(name))}",
        "name": name,
        "panes": [
            {"id": f"pane_{i}", "tabs": [{"id": f"tab_{i}_{t}", "content_kind": "terminal"} for t in range(n)]}
            for i, n in enumerate(tabs_per_pane)
        ],
    }


def _executable(path: Path, body: str) -> None:
    path.write_text("#!" + sys.executable + "\nimport sys\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _seed(state_dir: Path, slug: str) -> None:
    ws = state_dir / _GROUP / "worktrees" / slug
    ws.mkdir(parents=True)
    (ws / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "group": _GROUP, "slug": slug, "branch": f"worktree-{slug}", "members": []}),
        encoding="utf-8",
    )


def _list(
    tmp_path: Path,
    *,
    cmux_rows: list[dict] | None,
    self_name: str = _HOST,
    argv: tuple[str, ...] = ("list", "-ag", "--json"),
) -> tuple[dict[str, dict], str]:
    """`camp list -ag --json` on a cmux host holding the workspaces
    `running`, `closed` and `in-tmux`, where tmux runs only `in-tmux`'s
    session and cmux holds *cmux_rows* (``None``: cmux does not answer)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    in_tmux = workspace_session_name(_GROUP, "in-tmux")
    _executable(bin_dir / "tmux", f"sys.stdout.write('2|1700000000|1|{in_tmux}\\n')\n")
    cmux_bin = bin_dir / "cmux"
    if cmux_rows is not None:
        _executable(
            cmux_bin,
            f"assert sys.argv[1:] == ['workspace', 'list', '--tree', '--json'], sys.argv\n"
            f"sys.stdout.write({json.dumps(cmux_rows)!r})\n",
        )

    config_dir = tmp_path / "config"
    (config_dir / "groups").mkdir(parents=True)
    (config_dir / "hosts.toml").write_text(
        f'self_name = "{self_name}"\nsession_backend = "cmux"\ncmux_bin = "{cmux_bin}"\n', encoding="utf-8"
    )
    (config_dir / "groups" / f"{_GROUP}.toml").write_text(
        f'[group]\nname = "{_GROUP}"\n\n[[members]]\nname = "m"\nrepo_root = "/nonexistent/m"\n',
        encoding="utf-8",
    )
    state_dir = tmp_path / "state"
    for slug in ("running", "closed", "in-tmux"):
        _seed(state_dir, slug)

    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "CAMP_CONFIG_DIR": str(config_dir),
        "CAMP_STATE_DIR": str(state_dir),
    }
    done = subprocess.run(
        [sys.executable, str(_CLI_CAMP), *argv],
        capture_output=True, text=True, env=env, cwd=tmp_path, timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return {r["slug"]: r for r in json.loads(done.stdout)}, done.stderr


def _session(row: dict) -> dict:
    return {k: row[k] for k in ("state", "window_count", "attached", "tmux_session", "backend")}


def test_a_cmux_hosts_listing_reads_each_session_from_the_backend_it_lives_in(tmp_path: Path) -> None:
    rows, _err = _list(
        tmp_path,
        cmux_rows=[
            _row(f"{_GROUP}/running@{_HOST}", 2, 1),
            _row(f"{_GROUP}/ghost@{_HOST}", 1),  # no workspace has this row
            _row(f"{_GROUP}/closed@{_HOST} (old)", 1),  # not exactly the session's name
            _row("Home", 1),
        ],
    )

    assert set(rows) == {"running", "closed", "in-tmux"}
    assert _session(rows["running"]) == {
        "state": "running", "window_count": 3, "attached": None,
        "tmux_session": f"{_GROUP}/running@{_HOST}", "backend": "cmux",
    }
    assert _session(rows["closed"]) == {
        "state": "none", "window_count": 0, "attached": None,
        "tmux_session": f"{_GROUP}/closed@{_HOST}", "backend": "cmux",
    }
    assert _session(rows["in-tmux"]) == {
        "state": "running", "window_count": 2, "attached": True,
        "tmux_session": workspace_session_name(_GROUP, "in-tmux"), "backend": "tmux",
    }
    assert {r["host"] for r in rows.values()} == {_HOST}


def test_a_cmux_server_that_does_not_answer_leaves_its_sessions_unknown(tmp_path: Path) -> None:
    rows, err = _list(tmp_path, cmux_rows=None)

    assert _session(rows["running"]) == {
        "state": "unknown", "window_count": None, "attached": None,
        "tmux_session": f"{_GROUP}/running@{_HOST}", "backend": "cmux",
    }
    assert rows["closed"]["state"] == "unknown"
    assert rows["in-tmux"]["state"] == "running"
    assert "cmux did not answer" in err


def test_a_hosts_toml_camp_cannot_read_lists_tmux_alone_and_says_why(tmp_path: Path) -> None:
    # `-a` itself refuses a hosts.toml whose self_name it cannot read; this
    # host's own listing is what camp attach and camp stop read too.
    rows, err = _list(
        tmp_path,
        cmux_rows=[_row(f"{_GROUP}/running@{_HOST}", 1)],
        self_name="Not A Host",
        argv=("list", "--group", _GROUP, "--json"),
    )

    assert {slug: r["backend"] for slug, r in rows.items()} == {
        "running": "tmux", "closed": "tmux", "in-tmux": "tmux",
    }
    assert rows["running"]["state"] == "none"
    assert rows["in-tmux"]["state"] == "running"
    assert "cannot tell this host's session backend" in err
