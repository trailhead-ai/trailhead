"""Tests for trailhead/launch_profile.py — the harness-neutral hub launch profile
and its role path resolver. Every test injects env/platform with tmp roots, so
nothing reaches the live install.
"""

import os
import stat
import subprocess
from pathlib import Path

import pytest

from trailhead.launch_profile import (
    BUILD_PROFILE,
    LaunchProfileError,
    CREDENTIAL_DIRS,
    HUB_PROFILE,
    RITUAL_PROFILE,
    InvalidAccountError,
    LaunchProfile,
    UnknownRoleError,
    hub_config_path,
    hub_home,
    mirrors_path,
    resolve_profile,
    session_write_roots,
    validate_account,
)
from trailhead.launch_profile import hubs_root
from trailhead.paths import PathResolutionError, cache_home, config_dir
from trailhead.ranger.config import HubConfig, write_hub_config


def _env(tmp_path: Path, **overrides: str) -> dict[str, str]:
    env = {
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg" / "config"),
        "XDG_STATE_HOME": str(tmp_path / "xdg" / "state"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg" / "cache"),
    }
    env.update(overrides)
    return env


def test_hub_profile_resolves_every_role_under_the_injected_roots(tmp_path):
    env = _env(tmp_path)
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux")
    assert r.paths["hub-home"] == tmp_path / "xdg/state/ranger/hubs/a"
    assert r.paths["lore-state"] == tmp_path / "xdg/state/lore"
    assert r.paths["cache"] == tmp_path / "xdg/cache"
    assert r.paths["token-store"] == tmp_path / "xdg/state/outpost"
    assert all(p.is_absolute() for p in r.paths.values())


def test_hub_profile_writes_are_an_allow_list_of_roles_and_token_store_is_read_denied(tmp_path):
    r = resolve_profile(HUB_PROFILE, "a", env=_env(tmp_path), platform="linux")
    assert set(r.writable) == {r.paths["hub-home"], r.paths["lore-state"], r.paths["cache"]}
    home = tmp_path / "home"
    assert r.read_denied == (r.paths["token-store"], *(home / rel for rel in CREDENTIAL_DIRS))


def _write_group(env: dict[str, str], name: str, repo_roots, *, account: str | None = None) -> Path:
    groups = config_dir("camp", env=env, platform="linux") / "groups"
    groups.mkdir(parents=True, exist_ok=True)
    text = f'[group]\nname = "{name}"\n'
    if account:
        text += f'[launch]\naccount = "{account}"\n'
    for i, root in enumerate(repo_roots):
        text += f'[[members]]\nname = "{name}-{i}"\nrepo_root = "{root}"\nbase = "main"\n'
    path = groups / f"{name}.toml"
    path.write_text(text)
    return path


def _checkouts(tmp_path: Path, *names: str) -> list[Path]:
    made = [tmp_path / "code" / n for n in names]
    for p in made:
        p.mkdir(parents=True)
    return [p.resolve() for p in made]


def _denied_checkouts(r) -> tuple[Path, ...]:
    return r.path_sets["operator-checkouts"]


@pytest.mark.parametrize("trailhead_index", [0, 1, 2])
def test_hub_denies_reading_every_member_checkout_except_the_one_trailhead_runs_from(tmp_path, trailhead_index):
    env = _env(tmp_path)
    members = _checkouts(tmp_path, "one", "two", "three")
    _write_group(env, "g", members)
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=members[trailhead_index])
    expected = {m for i, m in enumerate(members) if i != trailhead_index}
    assert set(_denied_checkouts(r)) == expected
    assert expected <= set(r.read_denied)
    assert members[trailhead_index] not in r.read_denied
    assert not set(members) & set(r.write_denied) and not set(members) & set(r.writable)


def test_hub_denies_checkouts_of_a_group_bound_to_another_account_and_of_its_own(tmp_path):
    env = _env(tmp_path)
    write_hub_config(HubConfig(name="Hub A", account="a", launch_account="~/acct-a"), env=env, platform="linux")
    mine, theirs, trailhead = _checkouts(tmp_path, "mine", "theirs", "trailhead")
    _write_group(env, "own", [mine, trailhead], account="~/acct-a")
    _write_group(env, "other", [theirs], account="~/acct-b")
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=trailhead)
    assert set(_denied_checkouts(r)) == {mine, theirs}


def test_a_linked_worktree_trailhead_checkout_leaves_the_clone_holding_its_git_data_readable(
    tmp_path, hermetic_git_env
):
    env = _env(tmp_path)
    _, worktree, common = _member_worktree(tmp_path, hermetic_git_env)
    clone = common.parent
    other_one, other_two = _checkouts(tmp_path, "other-one", "other-two")
    _write_group(env, "g", [clone, other_one, other_two])
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=worktree)
    assert set(_denied_checkouts(r)) == {other_one, other_two}
    assert clone not in r.read_denied


def test_member_checkouts_and_the_trailhead_checkout_are_compared_after_resolving_symlinks(tmp_path):
    env = _env(tmp_path)
    real_a, real_b = _checkouts(tmp_path, "real-a", "real-b")
    link_a = tmp_path / "link-a"
    link_a.symlink_to(real_a)
    link_b = tmp_path / "link-b"
    link_b.symlink_to(real_b)
    _write_group(env, "g", [link_a, real_b])
    # a symlinked member is the checkout it points at; a symlinked trailhead checkout likewise
    via_real = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=real_a)
    assert set(_denied_checkouts(via_real)) == {real_b}
    via_link = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=link_b)
    assert set(_denied_checkouts(via_link)) == {real_a}


def test_no_groups_folder_leaves_the_role_empty_and_the_hub_resolves(tmp_path):
    r = resolve_profile(HUB_PROFILE, "a", env=_env(tmp_path), platform="linux", install_root=tmp_path)
    assert _denied_checkouts(r) == ()


@pytest.mark.parametrize("kind", ["not-toml", "directory", "member-without-repo-root", "dangling-symlink"])
def test_a_group_file_that_cannot_be_read_refuses_the_hub_launch_naming_the_file(tmp_path, kind):
    env = _env(tmp_path)
    (trailhead,) = _checkouts(tmp_path, "trailhead")
    bad = _write_group(env, "bad", [])
    bad.unlink()
    if kind == "not-toml":
        bad.write_text("this is = = not toml\n")
    elif kind == "directory":
        bad.mkdir()
    elif kind == "dangling-symlink":
        bad.symlink_to(tmp_path / "gone.toml")
    else:
        bad.write_text('[group]\nname = "bad"\n[[members]]\nname = "x"\n')
    with pytest.raises(LaunchProfileError) as refused:
        resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=trailhead)
    assert str(bad) in str(refused.value)


@pytest.mark.parametrize("home", [None, ""])
def test_a_home_relative_repo_root_with_no_home_refuses_the_hub_launch_naming_the_group_file(tmp_path, home):
    env = _env(tmp_path)
    if home is None:
        del env["HOME"]
    else:
        env["HOME"] = home
    (trailhead,) = _checkouts(tmp_path, "trailhead")
    group = _write_group(env, "g", ["~/code/one"])
    checkouts_only = LaunchProfile(read_denied_roles=("operator-checkouts",))
    with pytest.raises(LaunchProfileError) as refused:
        resolve_profile(checkouts_only, "a", env=env, platform="linux", install_root=trailhead)
    assert str(group) in str(refused.value) and "HOME" in str(refused.value)


def test_a_symlinked_group_file_is_read_through_and_its_members_are_denied(tmp_path):
    env = _env(tmp_path)
    (trailhead,) = _checkouts(tmp_path, "trailhead")
    (theirs,) = _checkouts(tmp_path, "theirs")
    real = _write_group(env, "real", [theirs], account="~/acct-b")
    kept = tmp_path / "kept" / "real.toml"
    kept.parent.mkdir()
    real.rename(kept)
    real.symlink_to(kept)
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=trailhead)
    assert set(_denied_checkouts(r)) == {theirs}


def test_hub_denies_the_vaults_of_a_group_bound_to_another_account_and_keeps_its_own_readable(tmp_path):
    env = _env(tmp_path)
    write_hub_config(HubConfig(name="Hub A", account="a", launch_account="~/acct-a"), env=env, platform="linux")
    for name, account, vault in (("own", "~/acct-a", "mine"), ("other", "~/acct-b", "theirs")):
        group = _write_group(env, name, [], account=account)
        group.write_text(group.read_text() + f'[[lore_scopes]]\nname = "{vault}"\n')
    vaults = tmp_path / "xdg/state/lore/vaults"
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=tmp_path)
    assert vaults / "theirs" in r.read_denied
    assert vaults / "mine" not in r.read_denied


def test_a_hub_config_file_named_like_no_account_names_no_other_hub(tmp_path):
    env = _env(tmp_path)
    hubs = config_dir("ranger", env=env, platform="linux") / "hubs"
    write_hub_config(HubConfig(name="Hub A", account="a", launch_account="default"), env=env, platform="linux")
    write_hub_config(HubConfig(name="Hub C", account="c", launch_account="default"), env=env, platform="linux")
    # On a case-insensitive disk (macOS) A.json would be the hub's own a.json, so it is no stray there.
    strays = ["a_b.json", "-x.json", "b.json.bak"]
    if not (hubs / "A.json").exists():
        strays.append("A.json")
    for stray in strays:
        (hubs / stray).write_text("{}")
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=tmp_path)
    homes = {p for p in r.read_denied if hubs_root(env=env, platform="linux") in p.parents}
    assert homes == {hub_home("c", env=env, platform="linux")}


def test_the_other_vaults_role_still_reads_a_corrupt_group_file_leniently(tmp_path):
    env = _env(tmp_path)
    groups = config_dir("camp", env=env, platform="linux") / "groups"
    groups.mkdir(parents=True)
    (groups / "bad.toml").write_text("= = nope")
    lenient = LaunchProfile(read_denied_roles=("other-vaults",))
    assert resolve_profile(lenient, "a", env=env, platform="linux").read_denied == ()


def test_a_member_checkout_holding_the_trailhead_checkout_refuses_the_launch_naming_it_and_its_group_file(tmp_path):
    env = _env(tmp_path)
    parent = tmp_path / "code"
    trailhead = parent / "trailhead"
    trailhead.mkdir(parents=True)
    group = _write_group(env, "g", [parent])
    with pytest.raises(LaunchProfileError) as refused:
        resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=trailhead)
    message = str(refused.value)
    assert str(parent.resolve()) in message and str(group) in message and "repo_root" in message


@pytest.mark.parametrize("own_root", ["hub-home", "lore-state", "cache"])
def test_a_member_checkout_holding_one_of_the_hubs_own_roots_refuses_the_launch_naming_it(tmp_path, own_root):
    env = _env(tmp_path)
    (trailhead,) = _checkouts(tmp_path, "trailhead")
    root = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=trailhead).paths[own_root]
    holder = root.parent if own_root != "cache" else root
    holder.mkdir(parents=True, exist_ok=True)
    _write_group(env, "g", [holder])
    with pytest.raises(LaunchProfileError) as refused:
        resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=trailhead)
    assert str(holder.resolve()) in str(refused.value)


def test_a_member_checkout_holding_the_clone_of_a_linked_worktree_trailhead_refuses_the_launch_naming_both(
    tmp_path, hermetic_git_env
):
    env = _env(tmp_path)
    git_env = {**os.environ, **hermetic_git_env}

    def git(cwd: Path, *args: str) -> None:
        subprocess.run(["git", *args], cwd=cwd, env=git_env, check=True, capture_output=True)

    parent = tmp_path / "code"
    clone = parent / "trailhead"
    clone.mkdir(parents=True)
    git(clone, "init", "-q", "-b", "main")
    (clone / "a.txt").write_text("a\n")
    git(clone, "add", "a.txt")
    git(clone, "commit", "-q", "-m", "init")
    worktree = tmp_path / "linked" / "trailhead"
    git(clone, "worktree", "add", "-q", "-b", "other", str(worktree))
    group = _write_group(env, "g", [parent])
    with pytest.raises(LaunchProfileError) as refused:
        resolve_profile(HUB_PROFILE, "a", env=env, platform="linux", install_root=worktree)
    message = str(refused.value)
    assert str(parent.resolve()) in message and str(clone.resolve()) in message and str(group) in message


def test_ritual_and_build_launches_deny_no_member_checkout(tmp_path, hermetic_git_env):
    env = _env(tmp_path)
    workspace, worktree, common = _member_worktree(tmp_path, hermetic_git_env)
    members = [common.parent, *_checkouts(tmp_path, "other")]
    _write_group(env, "g", members)
    for profile in (RITUAL_PROFILE, BUILD_PROFILE):
        r = _resolved_in(profile, tmp_path, workspace)
        assert not set(members) & set(r.read_denied)


def test_hub_profile_denies_the_other_hubs_home_and_mirror_for_each_account_in_turn(tmp_path):
    env = _env(tmp_path)
    for name in ("a", "b"):
        write_hub_config(HubConfig(name=name, account=name, launch_account=f"~/acct-{name}"), env=env, platform="linux")
    for mine, theirs in (("a", "b"), ("b", "a")):
        r = resolve_profile(HUB_PROFILE, mine, env=env, platform="linux")
        for denied in (r.read_denied, r.write_denied):
            assert mirrors_path(theirs, env=env, platform="linux") in denied
            assert mirrors_path(mine, env=env, platform="linux") not in denied
        assert hub_home(theirs, env=env, platform="linux") in r.read_denied
        assert hub_home(mine, env=env, platform="linux") not in r.read_denied
        assert hub_home(theirs, env=env, platform="linux") not in r.write_denied


def test_changing_one_override_moves_exactly_the_roles_it_governs(tmp_path):
    base = resolve_profile(HUB_PROFILE, "a", env=_env(tmp_path), platform="linux").paths
    moved_env = _env(tmp_path, RANGER_STATE_DIR=str(tmp_path / "elsewhere"))
    moved = resolve_profile(HUB_PROFILE, "a", env=moved_env, platform="linux").paths
    assert moved["hub-home"] == tmp_path / "elsewhere/hubs/a"
    for role in ("lore-state", "cache", "token-store"):
        assert moved[role] == base[role]

    lore_env = _env(tmp_path, LORE_STATE_DIR=str(tmp_path / "lorestate"))
    lore = resolve_profile(HUB_PROFILE, "a", env=lore_env, platform="linux").paths
    assert lore["lore-state"] == tmp_path / "lorestate"
    for role in ("hub-home", "cache", "token-store"):
        assert lore[role] == base[role]

    cache_env = _env(tmp_path, XDG_CACHE_HOME=str(tmp_path / "c"))
    cache = resolve_profile(HUB_PROFILE, "a", env=cache_env, platform="linux").paths
    assert cache["cache"] == tmp_path / "c"
    for role in ("hub-home", "lore-state", "token-store"):
        assert cache[role] == base[role]

    ranger_cache_env = _env(tmp_path, RANGER_CACHE_DIR=str(tmp_path / "rc"))
    ranger_cache = resolve_profile(HUB_PROFILE, "a", env=ranger_cache_env, platform="linux").paths
    assert ranger_cache == base

    tok_env = _env(tmp_path, OUTPOST_STATE_DIR=str(tmp_path / "op"))
    tok = resolve_profile(HUB_PROFILE, "a", env=tok_env, platform="linux").paths
    assert tok["token-store"] == tmp_path / "op"
    for role in ("hub-home", "lore-state", "cache"):
        assert tok[role] == base[role]


def test_darwin_and_linux_resolve_to_xdg_never_library(tmp_path):
    env = {"HOME": str(tmp_path / "home")}
    darwin = resolve_profile(HUB_PROFILE, "a", env=env, platform="darwin").paths
    linux = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux").paths
    assert darwin == linux
    home = tmp_path / "home"
    assert darwin["hub-home"] == home / ".local/state/ranger/hubs/a"
    assert darwin["cache"] == home / ".cache"
    assert all("Library" not in str(p) for p in darwin.values())


def test_two_accounts_resolve_to_disjoint_locations(tmp_path):
    env = _env(tmp_path)
    a = resolve_profile(HUB_PROFILE, "a", env=env, platform="linux").paths
    b = resolve_profile(HUB_PROFILE, "b", env=env, platform="linux").paths
    homes = (a["hub-home"], b["hub-home"])
    assert homes[0] != homes[1]
    assert homes[0] not in homes[1].parents and homes[1] not in homes[0].parents
    ma, mb = mirrors_path("a", env=env, platform="linux"), mirrors_path("b", env=env, platform="linux")
    assert ma != mb and ma not in mb.parents and mb not in ma.parents
    assert hub_config_path("a", env=env, platform="linux") != hub_config_path(
        "b", env=env, platform="linux"
    )


def test_cache_role_is_the_xdg_cache_home_itself_and_follows_its_override(tmp_path):
    env = _env(tmp_path)
    r = resolve_profile(HUB_PROFILE, "a", env=env, platform="darwin")
    assert r.paths["cache"] == cache_home(env=env, platform="darwin")
    moved = _env(tmp_path, XDG_CACHE_HOME=str(tmp_path / "other"))
    r2 = resolve_profile(HUB_PROFILE, "a", env=moved, platform="darwin")
    assert r2.paths["cache"] == tmp_path / "other"


def test_ranger_location_helpers(tmp_path):
    env = _env(tmp_path)
    assert hub_config_path("acme", env=env, platform="linux") == (
        tmp_path / "xdg/config/ranger/hubs/acme.json"
    )
    assert hub_home("acme", env=env, platform="linux") == tmp_path / "xdg/state/ranger/hubs/acme"
    assert mirrors_path("acme", env=env, platform="linux") == (
        tmp_path / "xdg/cache/ranger/mirrors/acme"
    )


@pytest.mark.parametrize("bad", ["", "..", "a/b", "-a", "A", "a_b", "a b", ".", "a\n", "a/../b"])
def test_invalid_account_refused_before_any_path_is_built(tmp_path, bad):
    # An env that would itself fail path resolution proves validation runs first.
    env = {"XDG_STATE_HOME": "relative"}
    with pytest.raises(InvalidAccountError):
        resolve_profile(HUB_PROFILE, bad, env=env, platform="linux")
    with pytest.raises(InvalidAccountError):
        resolve_profile(LaunchProfile(writable_roles=("lore-state",)), bad, env=env, platform="linux")
    with pytest.raises(InvalidAccountError):
        hub_config_path(bad, env=env, platform="linux")
    with pytest.raises(InvalidAccountError):
        hub_home(bad, env=env, platform="linux")
    with pytest.raises(InvalidAccountError):
        mirrors_path(bad, env=env, platform="linux")


@pytest.mark.parametrize("good", ["a", "a1", "acme-corp", "0x", "a-"])
def test_valid_account_passes_validation(good):
    assert validate_account(good) == good


def test_unknown_role_refused_with_the_role_named():
    with pytest.raises(UnknownRoleError, match="scratch-disk"):
        LaunchProfile(writable_roles=("hub-home", "scratch-disk"))
    with pytest.raises(UnknownRoleError, match="mystery"):
        LaunchProfile(read_denied_roles=("mystery",))


def test_relative_override_refused(tmp_path):
    env = _env(tmp_path, RANGER_STATE_DIR="relative/dir")
    with pytest.raises(PathResolutionError):
        resolve_profile(HUB_PROFILE, "a", env=env, platform="linux")


def test_resolver_creates_nothing(tmp_path):
    env = _env(tmp_path)
    resolve_profile(HUB_PROFILE, "a", env=env, platform="linux")
    hub_config_path("a", env=env, platform="linux")
    assert list(tmp_path.iterdir()) == []


def test_session_write_roots_are_the_folders_the_profiles_write_and_follow_their_overrides(tmp_path):
    first = session_write_roots(env=_env(tmp_path), platform="linux")
    for under in ("xdg/state/camp", "xdg/state/lore", "xdg/cache", "xdg/state/ranger/hubs"):
        assert Path(tmp_path / under).resolve() in first
    moved = session_write_roots(
        env=_env(tmp_path, XDG_STATE_HOME=str(tmp_path / "moved"), XDG_CACHE_HOME=str(tmp_path / "cold")),
        platform="linux",
    )
    assert (tmp_path / "moved" / "camp").resolve() in moved and (tmp_path / "xdg/state/camp").resolve() not in moved
    assert (tmp_path / "cold").resolve() in moved and (tmp_path / "xdg/cache").resolve() not in moved
    assert Path("/tmp").resolve() in moved


def _member_worktree(tmp_path: Path, env: dict[str, str]) -> tuple[Path, Path, Path]:
    """A real source repository and, in a camp-shaped workspace, a linked worktree of it.

    Returns (workspace, member worktree, source repository's .git directory)."""
    git_env = {**os.environ, **env}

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
    member = workspace / "source"
    git(source, "worktree", "add", "-q", "-b", "feature", str(member))
    return workspace.resolve(), member.resolve(), (source / ".git").resolve()


def _vault(env: dict[str, str]) -> None:
    Path(env["XDG_STATE_HOME"], "lore", "vaults", "work").mkdir(parents=True, exist_ok=True)
    write_hub_config(HubConfig(name="Hub A", account="a", launch_account="default"), env=env, platform="linux")


def _resolved_in(profile, tmp_path, workspace):
    env = _env(tmp_path)
    _vault(env)
    return resolve_profile(profile, "a", env=env, platform="linux", workspace=workspace, vault="work")


def test_build_profile_writes_the_member_gitdir_and_the_common_objects_refs_logs_but_no_admin_file(
    tmp_path, hermetic_git_env
):
    workspace, member, common = _member_worktree(tmp_path, hermetic_git_env)
    gitdir = common / "worktrees" / "source"
    build = _resolved_in(BUILD_PROFILE, tmp_path, workspace)
    assert {gitdir, common / "objects", common / "refs", common / "logs"} <= set(build.writable)
    assert not {common, common / "worktrees", common / "config", common / "hooks", common / "info"} & set(
        build.writable
    )
    assert {
        common / "config", common / "hooks", common / "info",
        gitdir / "commondir", gitdir / "gitdir", gitdir / "config.worktree", gitdir / "modules",
    } <= set(build.write_denied)


def _victim_worktree(tmp_path: Path, env: dict[str, str]) -> tuple[Path, Path]:
    """A repository the build session has no business writing, with a linked worktree outside any
    workspace. Returns (that worktree, its repository's .git directory)."""
    git_env = {**os.environ, **env}

    def git(cwd: Path, *args: str) -> None:
        subprocess.run(["git", *args], cwd=cwd, env=git_env, check=True, capture_output=True)

    victim = tmp_path / "victim"
    victim.mkdir()
    git(victim, "init", "-q", "-b", "main")
    (victim / "a.txt").write_text("a\n")
    git(victim, "add", "a.txt")
    git(victim, "commit", "-q", "-m", "init")
    worktree = tmp_path / "victim-wt"
    git(victim, "worktree", "add", "-q", "-b", "other", str(worktree))
    return worktree.resolve(), (victim / ".git").resolve()


def _under(paths, root: Path) -> list[Path]:
    return [p for p in paths if root in (p, *p.parents)]


def test_a_symlinked_member_grants_no_git_write_in_the_repository_it_points_at(tmp_path, hermetic_git_env):
    workspace, member, common = _member_worktree(tmp_path, hermetic_git_env)
    victim_worktree, victim_common = _victim_worktree(tmp_path, hermetic_git_env)
    (workspace / "borrowed").symlink_to(victim_worktree)
    build = _resolved_in(BUILD_PROFILE, tmp_path, workspace)
    assert not _under(build.writable, victim_common)
    assert common / "objects" in build.writable


def test_a_member_whose_git_pointer_names_a_worktree_that_does_not_point_back_grants_no_git_write(
    tmp_path, hermetic_git_env
):
    workspace, member, common = _member_worktree(tmp_path, hermetic_git_env)
    victim_worktree, victim_common = _victim_worktree(tmp_path, hermetic_git_env)
    forged = workspace / "forged"
    forged.mkdir()
    (forged / ".git").write_text(f"gitdir: {victim_common / 'worktrees' / 'victim-wt'}\n")
    build = _resolved_in(BUILD_PROFILE, tmp_path, workspace)
    assert not _under(build.writable, victim_common)
    assert not _under(build.write_denied, victim_common)
    assert common / "objects" in build.writable


def test_a_worktree_gitdir_forged_inside_the_workspace_grants_no_git_write_in_the_repository_it_names(
    tmp_path, hermetic_git_env
):
    workspace, member, common = _member_worktree(tmp_path, hermetic_git_env)
    _, victim_common = _victim_worktree(tmp_path, hermetic_git_env)
    evil, forged_gitdir = workspace / "evil", workspace / ".forged-gitdir"
    evil.mkdir()
    forged_gitdir.mkdir()
    (evil / ".git").write_text(f"gitdir: {forged_gitdir}\n")
    (forged_gitdir / "gitdir").write_text(f"{evil / '.git'}\n")
    (forged_gitdir / "commondir").write_text(f"{victim_common}\n")
    build = _resolved_in(BUILD_PROFILE, tmp_path, workspace)
    assert not _under(build.writable, victim_common)
    assert not _under(build.write_denied, victim_common)
    assert common / "objects" in build.writable


def test_build_profile_writes_exactly_portages_holds_directory_of_portages_state_and_ritual_writes_none(
    tmp_path, hermetic_git_env
):
    workspace, member, common = _member_worktree(tmp_path, hermetic_git_env)
    portage_state = tmp_path / "xdg/state/portage"
    holds = portage_state / "holds"
    build = _resolved_in(BUILD_PROFILE, tmp_path, workspace)
    assert holds in build.writable
    assert portage_state not in build.writable and holds not in build.write_denied
    assert holds not in _resolved_in(RITUAL_PROFILE, tmp_path, workspace).writable


def test_ritual_profile_grants_no_write_under_the_common_git_directory(tmp_path, hermetic_git_env):
    workspace, member, common = _member_worktree(tmp_path, hermetic_git_env)
    ritual = _resolved_in(RITUAL_PROFILE, tmp_path, workspace)
    assert not [p for p in ritual.writable if common in (p, *p.parents)]


def _lock_git_to(common: Path, writable: tuple[Path, ...], denied: tuple[Path, ...]) -> None:
    """Take write permission from the whole source .git, then give it back only where *writable*
    reaches, minus *denied*: real permissions standing in for the sandbox's write list."""
    def chmod(path: Path, add: int = 0, remove: int = 0) -> None:
        if not path.is_symlink():
            path.chmod((stat.S_IMODE(path.lstat().st_mode) | add) & ~remove)

    def walk(root: Path, add: int = 0, remove: int = 0):
        chmod(root, add, remove)
        for current, dirs, files in os.walk(root):
            for name in (*dirs, *files):
                chmod(Path(current, name), add, remove)

    walk(common, remove=0o222)
    for path in writable:
        if common in path.parents and path.exists():
            walk(path, add=0o200)
    for path in denied:
        if path.exists():
            walk(path, remove=0o222)


def _unlock(common: Path) -> None:
    for current, dirs, files in os.walk(common):
        for name in (".", *dirs, *files):
            path = Path(current, name)
            if not path.is_symlink():
                path.chmod(stat.S_IMODE(path.lstat().st_mode) | 0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores the permission bits this stands on")
@pytest.mark.parametrize(
    ("profile", "committed"), [(BUILD_PROFILE, True), (RITUAL_PROFILE, False)], ids=["build", "ritual"]
)
def test_a_real_commit_in_the_member_succeeds_with_the_build_write_set_and_not_the_ritual_one(
    tmp_path, hermetic_git_env, profile, committed
):
    workspace, member, common = _member_worktree(tmp_path, hermetic_git_env)
    resolved = _resolved_in(profile, tmp_path, workspace)
    _lock_git_to(common, resolved.writable, resolved.write_denied)
    try:
        (member / "b.txt").write_text("b\n")
        stage = subprocess.run(
            ["git", "add", "b.txt"], cwd=member, env=hermetic_git_env, capture_output=True, text=True
        )
        commit = subprocess.run(
            ["git", "commit", "-q", "-m", "work"], cwd=member, env=hermetic_git_env, capture_output=True, text=True
        )
        assert (stage.returncode == 0 and commit.returncode == 0) is committed, stage.stderr + commit.stderr
        if committed:
            log = subprocess.run(
                ["git", "log", "-1", "--format=%s"], cwd=member, env=hermetic_git_env, capture_output=True, text=True
            )
            assert log.stdout.strip() == "work"
            config = subprocess.run(
                ["git", "config", "x.y", "z"], cwd=member, env=hermetic_git_env, capture_output=True, text=True
            )
            assert config.returncode != 0
    finally:
        _unlock(common)
