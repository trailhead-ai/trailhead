"""Harness-neutral launch profile for a role, and its path resolver.

A profile declares what a launched session may touch, naming every directory
by *role* rather than by path. ``resolve_profile`` turns a profile plus an
account short name into absolute basedir paths for a host; each harness
implementation renders the resolved profile into its own settings.

Write rules are an allow-list of writable roles only. A harness whose
user-level write list merges with the session's narrows by deriving denials
itself; the profile carries no deny-write list.

``git_guarded_roles`` names writable roles that hold git repositories whose
administrative files (``config``, ``hooks``, ``info``) the session must never
write: a harness's own protection of them covers only the session's working
directory, and a planted filter, hook or ``core.*`` setting would later run
unsandboxed in whatever tool next touches the repository. The ritual profile guards
the lore state root, where every vault lives as a git working tree. A guarded role
that is not writable adds nothing, since a harness only denies what it would
otherwise allow.

``workspace`` is the one caller-supplied role: ``resolve_profile`` validates the path the
caller names (see :func:`validate_workspace`) instead of deriving it from the account.

``read_denied_roles`` may name *set* roles, which resolve to every path of a kind that
belongs to some other account: their group vaults and harness configuration directories.
The other accounts are the camp groups whose launch account differs from this account's own
(only the default account has a launch account, the harness's own configuration); a vault
that one of this account's own groups also binds is never denied.

``credential-dirs`` is a set role that resolves ``CREDENTIAL_DIRS`` against the home of the
environment given; both the session's read denials and its setup steps' sandbox use it.
``workspace-guards`` is a set role derived from the workspace: its ``manifest.json`` and, for
each direct subdirectory of it that holds a ``.git`` entry (a member's worktree), that
member's ``MEMBER_GUARDED_NAMES``. It is read from disk when the profile resolves, so a
member created later is not named.

``unnamed-vaults`` is a set role derived from the one vault the caller names: every directory
under the lore state's ``vaults`` root except that vault (and any entry that resolves to it).
It is read from disk when the profile resolves.

``user_granted_roles`` names directories the session may write only where the user-level
settings already allow them: the harness adds each one the user's write list covers to the
session's write roots and leaves out the rest, so a user who never allowed one keeps a
working launch rather than a never-widen refusal. ``camp-locks`` and ``inject-queues`` are
derived from the workspace: its group's ``worktrees/.locks`` folder, which holds the slug
lockfile camp takes on every activation and setup, and the group's ``inject_queues`` folder,
which holds every workspace's activation queue. Each holds every workspace of the group, so
a session that may write one may write a sibling's lock or queue; another group's are
never named.

``readable_roles`` names directories the session may read although they lie outside its
write roots; the harness grants read access and no write there.

All resolution goes through ``trailhead.paths`` and creates nothing.
"""

from __future__ import annotations

import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from trailhead.paths import cache_home, config_dir, state_dir

ROLE_LORE_STATE = "lore-state"
ROLE_CACHE = "cache"
ROLE_TOKEN_STORE = "token-store"
ROLE_WORKSPACE = "workspace"
ROLE_PLUGIN_TREE = "plugin-tree"
ROLE_OTHER_VAULTS = "other-vaults"
ROLE_OTHER_ACCOUNT_CONFIGS = "other-account-configs"
ROLE_CREDENTIAL_DIRS = "credential-dirs"
ROLE_WORKSPACE_GUARDS = "workspace-guards"
ROLE_UNNAMED_VAULTS = "unnamed-vaults"
ROLE_CAMP_LOCKS = "camp-locks"
ROLE_INJECT_QUEUES = "inject-queues"
_WORKSPACE_DERIVED_ROLES = (ROLE_CAMP_LOCKS, ROLE_INJECT_QUEUES)

#: Credential stores under the account's home that a session may neither read nor send to an
#: allowed domain, named relative to the home. ``~/.npmrc`` is deliberately absent: installs
#: from a private registry authenticate with it, so setup steps must still read it.
CREDENTIAL_DIRS = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".config/gh",
    ".netrc",
    ".git-credentials",
    ".kube",
    ".config/gcloud",
    ".azure",
    ".docker",
)

#: What a member directory holds that the operator's own tools later act on: the git pointer
#: (whose target's config can run commands unsandboxed), harness settings and MCP servers.
MEMBER_GUARDED_NAMES = (".git", ".claude", ".mcp.json")


_ACCOUNT_RE = re.compile(r"[a-z0-9][a-z0-9-]*")

RITUAL_ROLE = "ritual"
#: The one account with a launch account: the harness's own default configuration.
DEFAULT_ACCOUNT = "default"
VAULT_NAME_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_VAULT_NAME_RE = re.compile(VAULT_NAME_PATTERN)


class LaunchProfileError(ValueError):
    """Base class for launch-profile errors."""


class InvalidAccountError(LaunchProfileError):
    """The account short name does not match ^[a-z0-9][a-z0-9-]*$."""


class UnknownRoleError(LaunchProfileError):
    """A profile names a directory role the resolver does not know."""


class WorkspaceError(LaunchProfileError):
    """The workspace path is missing, outside camp's worktrees root, or not a camp workspace."""


class VaultError(LaunchProfileError):
    """The vault name is missing, malformed, or not a vault directory directly under the vaults root."""


def validate_account(account: str) -> str:
    if not _ACCOUNT_RE.fullmatch(account):
        raise InvalidAccountError(
            f"account {account!r} is not a valid short name; it must match ^[a-z0-9][a-z0-9-]*$"
        )
    return account


def outpost_state(*, env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """Outpost's whole state directory: its database folder, the operator credential and every
    session's credentials."""
    return state_dir("outpost", env=env, platform=platform)


def plugin_tree(*, env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """The parent of every harness's composed plugin tree (``<root>/<harness name>``)."""
    return state_dir("trailhead", env=env, platform=platform) / "composed"


def validate_workspace(
    workspace: str | os.PathLike[str],
    *,
    env: dict[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """The real path of a camp workspace, or :class:`WorkspaceError`.

    Camp keeps a workspace at ``<camp state>/<group>/worktrees/<slug>`` with a
    ``manifest.json`` in it. Symlinks are resolved before the check, so a link under the
    root that points elsewhere is refused and a link that points at another workspace is
    that workspace. A symlink loop resolves to a path that is not a directory.
    """
    root = Path(os.path.realpath(state_dir("camp", env=env, platform=platform)))
    real = Path(os.path.realpath(workspace))
    if root != real and root not in real.parents:
        raise WorkspaceError(
            f"workspace {workspace} resolves to {real}, which is outside camp's worktrees root {root}"
        )
    parts = real.relative_to(root).parts
    if len(parts) != 3 or parts[1] != "worktrees":
        raise WorkspaceError(
            f"workspace {workspace} is not a camp workspace (expected {root}/<group>/worktrees/<slug>)"
        )
    if not real.is_dir():
        raise WorkspaceError(
            f"workspace {workspace} is not an existing directory; create it with `camp new` first"
        )
    if not (real / "manifest.json").is_file():
        raise WorkspaceError(
            f"workspace {workspace} has no camp manifest ({real / 'manifest.json'}); refusing"
        )
    return real


def workspace_containing(
    directory: str | os.PathLike[str],
    *,
    env: dict[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """The real path of the camp workspace *directory* is in, or :class:`WorkspaceError`.

    Symlinks in *directory* are resolved first; the workspace is its first three components under camp's
    state folder, checked as :func:`validate_workspace` checks one. This is the derivation Outpost makes
    from a session's working folder when it registers the session.
    """
    root = Path(os.path.realpath(state_dir("camp", env=env, platform=platform)))
    real = Path(os.path.realpath(directory))
    if root not in real.parents:
        raise WorkspaceError(f"{directory} resolves to {real}, which is outside camp's worktrees root {root}")
    return validate_workspace(root.joinpath(*real.relative_to(root).parts[:3]), env=env, platform=platform)


def _vaults_root(env, platform) -> Path:
    return state_dir("lore", env=env, platform=platform) / "vaults"


def validate_vault(
    vault: str,
    *,
    env: dict[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """The real path of the named lore vault, or :class:`VaultError`.

    The name must be a plain directory name (``VAULT_NAME_PATTERN``), and the directory
    must exist directly under the lore state's ``vaults`` root once symlinks are resolved:
    a link that points out of the root, or at another vault, is refused.
    """
    if not _VAULT_NAME_RE.fullmatch(vault):
        raise VaultError(
            f"--vault {vault!r} is not a vault name; it must match {VAULT_NAME_PATTERN} "
            "(see `lore vault ls` for the names)"
        )
    root = _vaults_root(env, platform)
    real = Path(os.path.realpath(root / vault))
    if real != Path(os.path.realpath(root)) / vault:
        raise VaultError(
            f"--vault {vault!r} resolves to {real}, which is not a vault directly under {root}; "
            "name a vault from `lore vault ls`"
        )
    if not real.is_dir():
        raise VaultError(f"--vault {vault!r} is not an existing vault under {root}; name one from `lore vault ls`")
    return real


def _unnamed_vaults(vault: Path, env, platform) -> tuple[Path, ...]:
    root = _vaults_root(env, platform)
    if not root.is_dir():
        return ()
    return tuple(p for p in sorted(root.iterdir()) if p.is_dir() and not os.path.samefile(p, vault))


def _expand_home(value: str, env: dict[str, str] | None) -> str:
    home = (env if env is not None else os.environ).get("HOME", "")
    return home + value[1:] if value == "~" or value.startswith("~/") else value


def _groups(env, platform) -> list[dict]:
    """Every camp group file that parses; one that does not declares nothing."""
    groups = config_dir("camp", env=env, platform=platform) / "groups"
    parsed: list[dict] = []
    if groups.is_dir():
        for toml_file in sorted(groups.glob("*.toml")):
            try:
                parsed.append(tomllib.loads(toml_file.read_text()))
            except (OSError, tomllib.TOMLDecodeError):
                continue
    return parsed


def _group_launch_account(group: dict, env) -> str | None:
    launch = group.get("launch")
    value = launch.get("account") if isinstance(launch, dict) else None
    return _expand_home(value, env) if isinstance(value, str) else None


def _group_vaults(group: dict, env, platform) -> list[Path]:
    paths: list[Path] = []
    lore = state_dir("lore", env=env, platform=platform)
    for key in ("lore_scopes", "shared_vaults"):
        entries = group.get(key)
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                paths.append(lore / "vaults" / entry["name"])
                if isinstance(entry.get("root"), str):
                    paths.append(Path(_expand_home(entry["root"], env)))
    return paths


def _other_groups(account: str, env, platform) -> tuple[list[dict], list[dict]]:
    """``(own groups, other groups)``: those on this account's launch account and the rest."""
    groups = _groups(env, platform)
    own = [g for g in groups if _group_launch_account(g, env) is None]
    return own, [g for g in groups if g not in own]


def _other_vaults(account: str, env, platform) -> tuple[Path, ...]:
    own, other = _other_groups(account, env, platform)
    kept = {p for g in own for p in _group_vaults(g, env, platform)}
    denied = dict.fromkeys(p for g in other for p in _group_vaults(g, env, platform) if p not in kept)
    return tuple(denied)


def _other_account_configs(account: str, env, platform) -> tuple[Path, ...]:
    """Launch-account directories the camp groups declare. The default account, the only one
    with a launch account, has no path a harness-neutral resolver can name, so it is never
    listed."""
    _, other = _other_groups(account, env, platform)
    declared = [_group_launch_account(g, env) for g in other]
    return tuple(dict.fromkeys(Path(a) for a in declared if a))


def _credential_dirs(account: str, env, platform) -> tuple[Path, ...]:
    home = (env if env is not None else os.environ).get("HOME")
    root = Path(home) if home else Path.home()
    return tuple(root / rel for rel in CREDENTIAL_DIRS)


def _workspace_guards(workspace: Path) -> tuple[Path, ...]:
    guarded = [workspace / "manifest.json"]
    for member in sorted(p for p in workspace.iterdir() if p.is_dir() and os.path.lexists(p / ".git")):
        guarded.extend(member / name for name in MEMBER_GUARDED_NAMES)
    return tuple(guarded)


#: Set roles read from the workspace's contents when the profile resolves.
_WORKSPACE_SET_RESOLVERS = {
    ROLE_WORKSPACE_GUARDS: _workspace_guards,
}

_ROLE_SET_RESOLVERS = {
    ROLE_CREDENTIAL_DIRS: _credential_dirs,
    ROLE_OTHER_VAULTS: _other_vaults,
    ROLE_OTHER_ACCOUNT_CONFIGS: _other_account_configs,
}

_ROLE_RESOLVERS = {
    ROLE_PLUGIN_TREE: lambda a, e, p: plugin_tree(env=e, platform=p),
    ROLE_LORE_STATE: lambda a, e, p: state_dir("lore", env=e, platform=p),
    ROLE_CACHE: lambda a, e, p: cache_home(env=e, platform=p),
    ROLE_TOKEN_STORE: lambda a, e, p: outpost_state(env=e, platform=p),
}


@dataclass(frozen=True)
class LaunchProfile:
    writable_roles: tuple[str, ...] = ()
    git_guarded_roles: tuple[str, ...] = ()
    read_denied_roles: tuple[str, ...] = ()
    write_denied_roles: tuple[str, ...] = ()
    readable_roles: tuple[str, ...] = ()
    user_granted_roles: tuple[str, ...] = ()
    network_allowed_hosts: tuple[str, ...] = ()
    mcp_servers: tuple[str, ...] = ()
    # Plugin skills the session may not invoke, by their qualified names (``plugin:skill``).
    denied_skills: tuple[str, ...] = ()
    # Trailhead plugins turned off for this session alone, by plugin name; the session never
    # sees their skills, agents or hooks. The user's own enabled set is untouched elsewhere.
    disabled_plugins: tuple[str, ...] = ()
    # Text added to the session's system prompt that tells it what role it runs in.
    role_instructions: str | None = None
    never_prompt: bool = True
    model: str | None = None
    effort: str | None = None

    def __post_init__(self) -> None:
        known = (
            *_ROLE_RESOLVERS, *_ROLE_SET_RESOLVERS, *_WORKSPACE_SET_RESOLVERS, ROLE_WORKSPACE, ROLE_UNNAMED_VAULTS,
            *_WORKSPACE_DERIVED_ROLES,
        )
        for role in (
            *self.writable_roles,
            *self.git_guarded_roles,
            *self.read_denied_roles,
            *self.write_denied_roles,
            *self.readable_roles,
            *self.user_granted_roles,
        ):
            if role not in known:
                raise UnknownRoleError(f"unknown directory role {role!r} in launch profile")


@dataclass(frozen=True)
class ResolvedProfile:
    profile: LaunchProfile
    account: str
    paths: dict[str, Path]
    path_sets: dict[str, tuple[Path, ...]] = field(default_factory=dict)

    @property
    def writable(self) -> tuple[Path, ...]:
        return self._paths_of(self.profile.writable_roles)

    @property
    def user_granted(self) -> tuple[Path, ...]:
        return tuple(self.paths[r] for r in self.profile.user_granted_roles if r in self.paths)

    @property
    def readable(self) -> tuple[Path, ...]:
        return tuple(self.paths[r] for r in self.profile.readable_roles)

    def _paths_of(self, roles: tuple[str, ...]) -> tuple[Path, ...]:
        found: list[Path] = []
        for role in roles:
            found.extend(self.path_sets[role] if role in self.path_sets else (self.paths[role],))
        return tuple(found)

    @property
    def read_denied(self) -> tuple[Path, ...]:
        return self._paths_of(self.profile.read_denied_roles)

    @property
    def write_denied(self) -> tuple[Path, ...]:
        return self._paths_of(self.profile.write_denied_roles)


RITUAL_PROFILE = LaunchProfile(
    writable_roles=(ROLE_WORKSPACE, ROLE_LORE_STATE, ROLE_CACHE),
    git_guarded_roles=(ROLE_LORE_STATE,),
    read_denied_roles=(
        ROLE_TOKEN_STORE,
        ROLE_OTHER_VAULTS,
        ROLE_OTHER_ACCOUNT_CONFIGS,
        ROLE_CREDENTIAL_DIRS,
    ),
    write_denied_roles=(ROLE_OTHER_VAULTS, ROLE_WORKSPACE_GUARDS, ROLE_UNNAMED_VAULTS),
    readable_roles=(ROLE_PLUGIN_TREE,),
    user_granted_roles=(ROLE_CAMP_LOCKS, ROLE_INJECT_QUEUES),
    network_allowed_hosts=(),
    mcp_servers=(),
    never_prompt=True,
    model=None,
    effort=None,
)


def scratch_dirs() -> set[Path]:
    """System temp, symlink-free: ``/tmp``, ``/private/tmp`` and the platform temp dir."""
    return {Path(os.path.realpath(p)) for p in ("/tmp", "/private/tmp", tempfile.gettempdir())}


def session_write_roots(*, env: dict[str, str] | None = None, platform: str | None = None) -> tuple[Path, ...]:
    """Every folder a launched session's sandbox may write, symlink-free: what the ritual profile
    lists as writable (its workspace lies under camp's state folder) and system temp. A path
    under one is one a session can change.
    """
    roots: list[Path] = []
    for role in RITUAL_PROFILE.writable_roles:
        if role == ROLE_WORKSPACE:
            roots.append(state_dir("camp", env=env, platform=platform))
        else:
            roots.append(_ROLE_RESOLVERS[role]("", env, platform))
    roots.extend(scratch_dirs())
    return tuple(dict.fromkeys(Path(os.path.realpath(r)) for r in roots))


def resolve_profile(
    profile: LaunchProfile,
    account: str,
    *,
    env: dict[str, str] | None = None,
    platform: str | None = None,
    workspace: str | os.PathLike[str] | None = None,
    without_workspace: bool = False,
    vault: str | None = None,
) -> ResolvedProfile:
    """Resolve *profile*'s roles for *account*.

    ``without_workspace`` resolves a workspace-taking profile with no workspace, for a
    caller that reads only what does not depend on one (the ``workspace`` role is then
    absent from the result's paths); it is refused alongside a *workspace*.

    A profile that write-denies ``unnamed-vaults`` needs the one *vault* its session may write
    (see :func:`validate_vault`); a profile that does not takes none.
    """
    validate_account(account)
    roles = dict.fromkeys(
        (
            *profile.writable_roles,
            *profile.git_guarded_roles,
            *profile.read_denied_roles,
            *profile.write_denied_roles,
            *profile.readable_roles,
            *profile.user_granted_roles,
        )
    )
    wants_workspace = any(r in roles for r in (ROLE_WORKSPACE, *_WORKSPACE_SET_RESOLVERS, *_WORKSPACE_DERIVED_ROLES))
    if without_workspace and workspace is not None:
        raise WorkspaceError("without_workspace and a workspace were both given")
    if wants_workspace and workspace is None and not without_workspace:
        raise WorkspaceError("a ritual session needs a workspace; none was given")
    if workspace is not None and not wants_workspace:
        raise WorkspaceError("this profile takes no workspace")
    wants_vault = ROLE_UNNAMED_VAULTS in roles
    if wants_vault and vault is None and not without_workspace:
        raise VaultError("a ritual session needs a vault; pass --vault <name> (see `lore vault ls`)")
    if vault is not None and not wants_vault:
        raise VaultError("this profile takes no vault")
    if vault is not None and without_workspace:
        raise VaultError("without_workspace and a vault were both given")
    paths: dict[str, Path] = {}
    path_sets: dict[str, tuple[Path, ...]] = {}
    for role in roles:
        if role == ROLE_UNNAMED_VAULTS:
            if not without_workspace:
                path_sets[role] = _unnamed_vaults(validate_vault(vault, env=env, platform=platform), env, platform)
        elif role == ROLE_WORKSPACE:
            if without_workspace:
                continue
            paths[role] = validate_workspace(workspace, env=env, platform=platform)
        elif role in _WORKSPACE_DERIVED_ROLES:
            if without_workspace:
                continue
            ws = validate_workspace(workspace, env=env, platform=platform)
            paths[role] = ws.parent / ".locks" if role == ROLE_CAMP_LOCKS else ws.parent.parent / "inject_queues"
        elif role in _WORKSPACE_SET_RESOLVERS:
            if without_workspace:
                continue
            path_sets[role] = _WORKSPACE_SET_RESOLVERS[role](validate_workspace(workspace, env=env, platform=platform))
        elif role in _ROLE_SET_RESOLVERS:
            path_sets[role] = _ROLE_SET_RESOLVERS[role](account, env, platform)
        else:
            paths[role] = _ROLE_RESOLVERS[role](account, env, platform)
    return ResolvedProfile(profile=profile, account=account, paths=paths, path_sets=path_sets)
