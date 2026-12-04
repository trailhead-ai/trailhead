"""Seam: events written through the real CLI land in the personal vault, travel through a
real `lore sync` to a bare remote, stay out of `lore search`, and read back.

    events.py append -> <vault>/events/<host>/<month>.jsonl -> lore sync -> remote clone
    events.py read (no --vault) -> lore vault ls --json -> every event
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner, seam_env
from trailhead.tests._git_support import make_hermetic_git_env

pytestmark = pytest.mark.seam_real

SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts" / "events.py"
RUN = "20261104T120000Z-a1b2c3"


def _run(argv, env, cwd=None):
    return subprocess.run(argv, capture_output=True, text=True, env=env, cwd=cwd)


def _git(cwd, env, *args):
    done = _run(["git", *args], env, cwd)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _append(env, host, seq, tmp_path):
    cfg = tmp_path / f"camp-{host}"
    cfg.mkdir(exist_ok=True)
    (cfg / "hosts.toml").write_text(f'self_name = "{host}"\n')
    return _run(
        [sys.executable, str(SCRIPT), "append", "--kind", "step-entered", "--runid", RUN,
         "--workspace", "none", "--session", "s1", "--ritual", "slice", "--step", "build",
         "--seq", str(seq), "--branch", "main", "--attempt", "1", "--spec", "the-spec"],
        {**env, "CAMP_CONFIG_DIR": str(cfg)},
    )


# inert-gate: allow wiring smoke: real lore, real git, real events CLI
def test_events_for_two_hosts_sync_to_a_remote_stay_out_of_search_and_read_back(tmp_path):
    lore = LoreRunner(tmp_path / "lore")
    env = make_hermetic_git_env(seam_env(lore, tmp_path), tmp_path)
    vault = lore.vault_path("default")
    remote = tmp_path / "remote.git"
    _git(tmp_path, env, "init", "--bare", "-b", "main", str(remote))
    _git(vault, env, "init", "-b", "main")
    created = lore(["record", "create", "--kind", "spec", "--title", "the-spec-record",
                    "--status", "draft", "--vault", "default"], "# the-spec-record\n\nProse.\n")
    assert created.returncode == 0, created.stderr
    _git(vault, env, "add", "-A")
    _git(vault, env, "commit", "-m", "seed")
    _git(vault, env, "remote", "add", "origin", str(remote))
    _git(vault, env, "push", "-u", "origin", "main")

    for seq, host in ((1, "hosta"), (2, "hostb"), (3, "hosta")):
        done = _append(env, host, seq, tmp_path)
        assert done.returncode == 0, done.stderr

    synced = _run(["lore", "sync"], env, vault)
    assert synced.returncode == 0, synced.stdout + synced.stderr

    clone = tmp_path / "clone"
    _git(tmp_path, env, "clone", str(remote), str(clone))
    committed = sorted(p.relative_to(clone).parts[:2] for p in (clone / "events").glob("*/*.jsonl"))
    assert committed == [("events", "hosta"), ("events", "hostb")]
    searched = _run(["lore", "search", "the-spec-record", "--json"], env, vault)
    assert searched.returncode == 0, searched.stderr
    assert "the-spec-record" in searched.stdout and "events/" not in searched.stdout
    read = _run([sys.executable, str(SCRIPT), "read", "--json"], env)
    assert read.returncode == 0, read.stderr
    assert [(e["seq"], e["source"]) for e in json.loads(read.stdout)] == [
        (1, "craft/hosta"), (2, "craft/hostb"), (3, "craft/hosta")
    ]
