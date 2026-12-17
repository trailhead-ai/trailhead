"""Tests for trailhead/launch_profile.py: the ritual launch profile and its role path resolver.
Every test injects env/platform with tmp roots, so nothing reaches the live install.
"""

import os
import subprocess
from pathlib import Path

import pytest

from trailhead.launch_profile import (
    CREDENTIAL_DIRS,
    RITUAL_PROFILE,
    InvalidAccountError,
    LaunchProfile,
    UnknownRoleError,
    resolve_profile,
    session_write_roots,
    validate_account,
)
from trailhead.paths import PathResolutionError, cache_home, config_dir

ROLES = ("lore-state", "cache", "token-store")


def _env(tmp_path: Path, **overrides: str) -> dict[str, str]:
    env = {
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg" / "config"),
        "XDG_STATE_HOME": str(tmp_path / "xdg" / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg" / "cache"),
    }
    env.update(overrides)
    return env


def _paths(env, platform="linux", account="a"):
    return resolve_profile(RITUAL_PROFILE, account, env=env, platform=platform, without_workspace=True).paths


def _write_group(env: dict[str, str], name: str, *, account: str | None = None, vault: str | None = None) -> Path:
    groups = config_dir("camp", env=env, platform="linux") / "groups"
    groups.mkdir(parents=True, exist_ok=True)
    text = f'[group]\nname = "{name}"\n'
    if account:
        text += f'[launch]\naccount = "{account}"\n'
    if vault:
        text += f'[[lore_scopes]]\nname = "{vault}"\n'
    path = groups / f"{name}.toml"
    path.write_text(text)
    return path


def test_the_ritual_profile_resolves_every_role_under_the_injected_roots(tmp_path):
    paths = _paths(_env(tmp_path))
    assert paths["lore-state"] == tmp_path / "xdg/state/lore"
    assert paths["cache"] == tmp_path / "xdg/cache"
    assert paths["token-store"] == tmp_path / "xdg/state/outpost"
    assert all(p.is_absolute() for p in paths.values())


def test_the_ritual_profile_denies_the_token_store_and_the_credential_folders(tmp_path):
    r = resolve_profile(RITUAL_PROFILE, "a", env=_env(tmp_path), platform="linux", without_workspace=True)
    home = tmp_path / "home"
    assert r.paths["token-store"] in r.read_denied
    assert all(home / rel in r.read_denied for rel in CREDENTIAL_DIRS)


def test_a_group_with_a_launch_account_has_its_vaults_and_account_denied_and_one_without_stays_readable(tmp_path):
    env = _env(tmp_path)
    _write_group(env, "own", vault="mine")
    _write_group(env, "other", account="~/acct-b", vault="theirs")
    vaults = tmp_path / "xdg/state/lore/vaults"
    r = resolve_profile(RITUAL_PROFILE, "default", env=env, platform="linux", without_workspace=True)
    assert vaults / "theirs" in r.read_denied
    assert tmp_path / "home" / "acct-b" in r.read_denied
    assert vaults / "mine" not in r.read_denied


def test_the_other_vaults_role_still_reads_a_corrupt_group_file_leniently(tmp_path):
    env = _env(tmp_path)
    groups = config_dir("camp", env=env, platform="linux") / "groups"
    groups.mkdir(parents=True)
    (groups / "bad.toml").write_text("= = nope")
    lenient = LaunchProfile(read_denied_roles=("other-vaults",))
    assert resolve_profile(lenient, "a", env=env, platform="linux").read_denied == ()


@pytest.mark.parametrize(
    "override, role, moved_to",
    [
        ("LORE_STATE_DIR", "lore-state", "lorestate"),
        ("XDG_CACHE_HOME", "cache", "c"),
        ("OUTPOST_STATE_DIR", "token-store", "op"),
    ],
)
def test_changing_one_override_moves_exactly_the_role_it_governs(tmp_path, override, role, moved_to):
    base = _paths(_env(tmp_path))
    moved = _paths(_env(tmp_path, **{override: str(tmp_path / moved_to)}))
    assert moved[role] == tmp_path / moved_to
    for other in ROLES:
        if other != role:
            assert moved[other] == base[other]


def test_darwin_and_linux_resolve_to_xdg_never_library(tmp_path):
    env = {"HOME": str(tmp_path / "home")}
    darwin = _paths(env, platform="darwin")
    assert darwin == _paths(env, platform="linux")
    assert darwin["cache"] == tmp_path / "home" / ".cache"
    assert all("Library" not in str(p) for p in darwin.values())


def test_cache_role_is_the_xdg_cache_home_itself_and_follows_its_override(tmp_path):
    env = _env(tmp_path)
    assert _paths(env, platform="darwin")["cache"] == cache_home(env=env, platform="darwin")
    assert _paths(_env(tmp_path, XDG_CACHE_HOME=str(tmp_path / "other")), platform="darwin")["cache"] == (
        tmp_path / "other"
    )


@pytest.mark.parametrize("bad", ["", "..", "a/b", "-a", "A", "a_b", "a b", ".", "a\n", "a/../b"])
def test_invalid_account_refused_before_any_path_is_built(tmp_path, bad):
    # An env that would itself fail path resolution proves validation runs first.
    env = {"XDG_STATE_HOME": "relative"}
    with pytest.raises(InvalidAccountError):
        resolve_profile(RITUAL_PROFILE, bad, env=env, platform="linux", without_workspace=True)
    with pytest.raises(InvalidAccountError):
        resolve_profile(LaunchProfile(writable_roles=("lore-state",)), bad, env=env, platform="linux")


@pytest.mark.parametrize("good", ["a", "a1", "acme-corp", "0x", "a-"])
def test_valid_account_passes_validation(good):
    assert validate_account(good) == good


def test_unknown_role_refused_with_the_role_named():
    with pytest.raises(UnknownRoleError, match="scratch-disk"):
        LaunchProfile(writable_roles=("cache", "scratch-disk"))
    with pytest.raises(UnknownRoleError, match="mystery"):
        LaunchProfile(read_denied_roles=("mystery",))


def test_relative_override_refused(tmp_path):
    with pytest.raises(PathResolutionError):
        _paths(_env(tmp_path, LORE_STATE_DIR="relative/dir"))


def test_resolver_creates_nothing(tmp_path):
    _paths(_env(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_session_write_roots_are_the_folders_the_profile_writes_and_follow_their_overrides(tmp_path):
    first = session_write_roots(env=_env(tmp_path), platform="linux")
    for under in ("xdg/state/camp", "xdg/state/lore", "xdg/cache"):
        assert Path(tmp_path / under).resolve() in first
    moved = session_write_roots(
        env=_env(tmp_path, XDG_STATE_HOME=str(tmp_path / "moved"), XDG_CACHE_HOME=str(tmp_path / "cold")),
        platform="linux",
    )
    assert (tmp_path / "moved" / "camp").resolve() in moved and (tmp_path / "xdg/state/camp").resolve() not in moved
    assert (tmp_path / "cold").resolve() in moved and (tmp_path / "xdg/cache").resolve() not in moved
    assert Path("/tmp").resolve() in moved


def test_ritual_profile_grants_no_write_under_the_common_git_directory(tmp_path, hermetic_git_env):
    git_env = {**os.environ, **hermetic_git_env}

    def git(cwd: Path, *args: str) -> None:
        subprocess.run(["git", *args], cwd=cwd, env=git_env, check=True, capture_output=True)

    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-q", "-b", "main")
    (source / "a.txt").write_text("a\n")
    git(source, "add", "a.txt")
    git(source, "commit", "-q", "-m", "init")
    workspace = tmp_path / "xdg/state/camp/grp/worktrees/ws1"
    workspace.mkdir(parents=True)
    (workspace / "manifest.json").write_text("{}")
    git(source, "worktree", "add", "-q", "-b", "feature", str(workspace / "source"))
    env = _env(tmp_path)
    Path(env["XDG_STATE_HOME"], "lore", "vaults", "work").mkdir(parents=True)
    common = (source / ".git").resolve()

    ritual = resolve_profile(
        RITUAL_PROFILE, "a", env=env, platform="linux", workspace=workspace.resolve(), vault="work"
    )

    assert not [p for p in ritual.writable if common in (p, *p.parents)]
