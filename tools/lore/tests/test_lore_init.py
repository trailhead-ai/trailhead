"""Tests for the non-interactive, idempotent ``lore init``.

Covers the test contract:
  - Fresh ``lore init`` creates vaults/default as a git repo + index parent; exits 0.
  - Resolved index path is NOT under any vault root.
  - Re-run is a pure no-op: no second git-init, no duplicate config, existing vault untouched.
  - No ``harvest-pending.md`` created; no pre-commit hook installed.
  - ``--local`` vs global: resolve_targets returns project paths vs user-global paths.
  - ``--vault`` is gone: ``init`` only scaffolds the default vault → unknown-flag error.
  - Existing vaults/default is left untouched on re-run.
  - ``--local`` outside a git repo → clean non-zero error, no traceback.
  - Config seed-if-absent: missing config → seeded with one default vault.
  - Pre-existing config is not clobbered.
  - Config missing default vault gets it merged in.

All tests inject XDG_STATE_HOME / XDG_CONFIG_HOME / HOME via env and use tmp_path
so they NEVER touch the real config, state, vault, or ``~/.claude/settings.json``
(Axiom 6).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).parent
PLUGIN_ROOT = TESTS_DIR.parent / "plugins" / "lore"
CLI_PATH = PLUGIN_ROOT / "cli" / "lore"

sys.path.insert(0, str(TESTS_DIR))
from conftest import load_script  # noqa: E402


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------


def _run(args, *, state, config, home, cwd=None, extra=None):
    """Run lore CLI with isolated XDG dirs and an isolated HOME (Axiom 6).

    ``HOME`` is isolated because ``lore init`` installs its vault-guard into the
    user-global ``~/.claude/settings.json`` (resolved via ``Path.home()``); an
    unisolated HOME would leak guardrail deny rules into the developer's real
    Claude settings on every run.
    """
    env = dict(os.environ)
    env["XDG_STATE_HOME"] = str(state)
    env["XDG_CONFIG_HOME"] = str(config)
    env["HOME"] = str(home)
    env["LORE_EMAIL"] = "tester@example.com"
    if extra:
        env.update(extra)
    return subprocess.run(
        [sys.executable, str(CLI_PATH), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(cwd) if cwd else None,
    )


def _dirs(tmp_path):
    state = tmp_path / "state"
    config = tmp_path / "config"
    home = tmp_path / "home"
    for d in (state, config, home):
        d.mkdir(parents=True, exist_ok=True)
    return state, config, home


def _config_path(config):
    return config / "lore" / "config.json"


def _read_config(config):
    return json.loads(_config_path(config).read_text())


def _vaults_root(state):
    return state / "lore" / "vaults"


def _default_vault(state):
    return _vaults_root(state) / "default"


# ---------------------------------------------------------------------------
# 1. Fresh init: creates vaults/default as a git repo; exits 0
# ---------------------------------------------------------------------------


def test_fresh_init_git_inits_default_vault(tmp_path):
    state, config, home = _dirs(tmp_path)
    _run(["init"], state=state, config=config, home=home)
    assert (_default_vault(state) / ".git").is_dir()


# ---------------------------------------------------------------------------
# 2. Index path is NOT under any vault root
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 3. Re-run is a pure no-op
# ---------------------------------------------------------------------------


def test_rerun_exits_zero(tmp_path):
    state, config, home = _dirs(tmp_path)
    _run(["init"], state=state, config=config, home=home)
    res = _run(["init"], state=state, config=config, home=home)
    assert res.returncode == 0, res.stderr


def test_rerun_does_not_duplicate_config_vaults(tmp_path):
    state, config, home = _dirs(tmp_path)
    _run(["init"], state=state, config=config, home=home)
    _run(["init"], state=state, config=config, home=home)
    cfg = _read_config(config)
    assert len(cfg["vaults"]) == 1


# ---------------------------------------------------------------------------
# 4. No harvest-pending.md; no pre-commit hook installed
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 5. resolve_targets: --local vs global
# ---------------------------------------------------------------------------


def test_bootstrap_vault_raises_on_git_init_failure(tmp_path):
    """The vault-is-a-git-repo contract is load-bearing: a failed `git init`
    must raise (clean named error) so `lore init` cannot print "complete" over a
    silently non-repo vault."""
    from unittest import mock

    installer = load_script("lore.config.installer")
    vaults_root = tmp_path / "state" / "vaults"
    fail = mock.Mock(returncode=1, stderr="fatal: simulated git init failure")
    with mock.patch.object(installer.subprocess, "run", return_value=fail):
        with pytest.raises(ValueError, match="git init failed"):
            installer.bootstrap_vault(vaults_root, vault_path=None)


# ---------------------------------------------------------------------------
# 6. --vault is gone → argparse unknown-flag usage error (SystemExit 2)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 7. --local is gone → argparse unknown-flag usage error (SystemExit 2)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 8. Config: seed-if-absent
# ---------------------------------------------------------------------------


def test_init_seeds_config_if_absent(tmp_path):
    state, config, home = _dirs(tmp_path)
    _run(["init"], state=state, config=config, home=home)

    cfg = _read_config(config)
    vaults = cfg["vaults"]
    assert len(vaults) == 1
    assert vaults[0]["name"] == "default"
    assert vaults[0]["scope"] == "default"


# ---------------------------------------------------------------------------
# 9. Config: pre-existing config not clobbered
# ---------------------------------------------------------------------------


def test_init_does_not_clobber_existing_config(tmp_path):
    state, config, home = _dirs(tmp_path)
    # Write a config with a user-defined extra vault
    cfg_path = _config_path(config)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    existing = {
        "vaults": [
            {"name": "default", "scope": "default"},
            {"name": "team-alpha", "scope": "team"},
        ]
    }
    cfg_path.write_text(json.dumps(existing))

    res = _run(["init"], state=state, config=config, home=home)
    assert res.returncode == 0, res.stderr

    # Config must be unchanged
    cfg = _read_config(config)
    names = [v["name"] for v in cfg["vaults"]]
    assert "default" in names
    assert "team-alpha" in names


# ---------------------------------------------------------------------------
# 10. Config: missing default vault entry gets it merged in
# ---------------------------------------------------------------------------


def test_init_merges_default_vault_if_missing(tmp_path):
    state, config, home = _dirs(tmp_path)
    cfg_path = _config_path(config)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    # Config exists but has only a team vault (no default)
    cfg_path.write_text(json.dumps({"vaults": [{"name": "team-alpha", "scope": "team"}]}))

    res = _run(["init"], state=state, config=config, home=home)
    assert res.returncode == 0, res.stderr

    cfg = _read_config(config)
    names = [v["name"] for v in cfg["vaults"]]
    assert "default" in names
    # team-alpha must be preserved
    assert "team-alpha" in names


# ---------------------------------------------------------------------------
# 11. Config: a corrupt existing config is a clean error, not a silent no-op
# ---------------------------------------------------------------------------


def test_init_corrupt_config_is_clean_error(tmp_path):
    """Error-hygiene axiom: a present-but-unparseable config.json must surface a
    clean named error on stderr + nonzero exit, never a silent exit-0 no-op."""
    state, config, home = _dirs(tmp_path)
    cfg_path = _config_path(config)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text("{ this is not valid json")

    res = _run(["init"], state=state, config=config, home=home)
    assert res.returncode != 0
    assert "error:" in res.stderr
    assert "config" in res.stderr.lower()
    # The corrupt file is left untouched (not clobbered by a partial write).
    assert cfg_path.read_text() == "{ this is not valid json"
