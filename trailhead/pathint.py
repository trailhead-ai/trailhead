"""PATH integration for trailhead — a shim dir + a brew-style `shellenv` endpoint.

trailhead does NOT edit your shell rc.  Instead, `trailhead install` builds a
shim directory under ``state_dir("trailhead")/bin/`` containing one wrapper per
selected CLI (camp/lore), and you add a single line to your shell profile:

    eval "$(/path/to/trailhead/bin/trailhead shellenv)"

``trailhead shellenv`` prints the export lines (TRAILHEAD_ROOT + the shim dir on
PATH) for your shell — exactly like ``brew shellenv``.  For the plugin CLIs
(camp/lore), the shim dir's *contents* encode which were selected
(``--no-camp`` etc.), so a single PATH entry is all the profile needs for
them, and re-running install updates it in place. The management CLI itself
(``trailhead``) is reached from a shell by the function described below; install
also writes a ``trailhead`` shim when the Outpost tool is enabled, for the Outpost
SessionStart hook, which runs under a plain ``sh`` where that function is not defined.

camp is the forcing case: it's the front door, run outside any Claude Code
session.  Each shim hardcodes TRAILHEAD_ROOT so the monorepo is reachable
without CLAUDE_PLUGIN_ROOT; shellenv also exports it for good measure.

``shellenv`` also emits a ``trailhead`` shell function so the management CLI
itself is invokable by bare name — self-refreshing: it always calls
``<repo-root>/bin/trailhead``, re-resolved from the profile line's own root at
every shell startup, never from install-time state. Emitted unconditionally of
which CLIs were selected, and only when ``<repo-root>/bin/trailhead`` exists
and is executable — a non-editable pip install has no checkout alongside it,
so nothing is emitted and the rest of the output stays eval-valid. The
function itself never enters the shim dir or the CLI selection machinery.

Shell detection: ``$SHELL`` basename, with a ``--shell`` override (fish|zsh|bash).
  fish → ``set -gx`` / ``fish_add_path``;  zsh/bash → ``export``.

Shim names are checked against a denylist of system binaries.

Every path interpolated into eval'd output (TRAILHEAD_ROOT, the shim dir, the
trailhead() target) is checked for shell metacharacters (``"``, backtick,
``$``, newline, backslash) that could break out of their quoted context; a
match raises ``PathIntegrationError`` instead of emitting unsafe output.
"""

from __future__ import annotations

import grp
import hashlib
import os
import pwd
import re
import shutil
import stat
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from trailhead.launch_profile import session_write_roots
from trailhead.paths import ensure_dir, state_dir

# ---------------------------------------------------------------------------
# System-binary denylist
# ---------------------------------------------------------------------------

_SHIM_DENYLIST = frozenset(
    {
        "python",
        "python3",
        "git",
        "ssh",
        "curl",
        "install",
        "update",
        "sh",
        "bash",
        "fish",
        "zsh",
    }
)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class PathIntegrationError(Exception):
    """Raised when the shim directory cannot be created/written, or when a
    value destined for interpolation into eval'd shellenv output contains a
    shell metacharacter that would make the output unsafe to eval."""


class PinnedCodeRefused(PathIntegrationError):
    """A shim that runs outside the sandbox was refused because code it would run could be changed by
    someone other than the operator (``check_pinned_code``). Only that shim is affected: the caller may
    build the others without it."""


class ShimDenylistError(Exception):
    """Raised when a requested shim name matches the system-binary denylist."""


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------


@dataclass
class PinnedShimOptions:
    """What one pinned shim adds to the shared pinned environment.

    ``extra_env``: variable names passed through when the caller has them set.
    ``fixed_env``: variables the shim sets to a value fixed when it is built.
    ``pass_state_env``: whether ``HOME`` and the state-folder variables are passed through from the
    caller; when false, ``fixed_env`` carries whatever of them the shim needs.
    ``pin_code``: the shim runs outside the sandbox, so building it refuses a repository root, script
    or interpreter a session could write (``check_pinned_code``), and it re-checks, each time it
    runs, that they are the ones it was built from.
    """

    extra_env: tuple[str, ...] = ()
    fixed_env: dict[str, str] = field(default_factory=dict)
    pass_state_env: bool = True
    pin_code: bool = False


@dataclass
class ShimDirResult:
    """Result of create_shims()."""

    shim_dir: Path
    shims: dict[str, Path]


# ---------------------------------------------------------------------------
# Repo root
# ---------------------------------------------------------------------------


def repo_root() -> Path:
    """Return the trailhead repo root containing this file, resolved.

    The single source of truth for "what checkout am I running from" —
    reused by shellenv_lines()'s default trailhead_root and by install.py's
    module-level repo-root constant, so the computation isn't duplicated
    (and doesn't drift) across call sites.
    """
    return Path(__file__).resolve().parent.parent


def trailhead_bin_executable(root: Path | str) -> bool:
    """Return True when ``<root>/bin/trailhead`` exists and is executable.

    The single source of truth for "does this checkout have a runnable
    ``bin/trailhead``" — used by ``_trailhead_function`` to decide whether
    shellenv emits the bare-name ``trailhead`` function, and by install's
    summary to decide whether it names ``trailhead`` as a command the
    shellenv line provides. A non-editable pip install has no checkout
    alongside it, so this is False there.
    """
    bin_path = Path(root) / "bin" / "trailhead"
    return bin_path.is_file() and os.access(bin_path, os.X_OK)


# ---------------------------------------------------------------------------
# Shell-injection guard
# ---------------------------------------------------------------------------

_UNSAFE_SHELL_CHARS = ('"', "`", "$", "\n", "\\")


def _reject_unsafe_for_eval(value: str, *, label: str) -> None:
    """Raise if ``value`` contains a character that would break out of the
    double-quoted context it's interpolated into in eval'd shellenv output.

    Applies to every path interpolated into shellenv output (TRAILHEAD_ROOT,
    the shim dir, and the trailhead() function body's target path) — a path
    containing one of these characters could inject arbitrary shell code into
    a profile that gets eval'd on every new shell.
    """
    for ch in _UNSAFE_SHELL_CHARS:
        if ch in value:
            raise PathIntegrationError(
                f"refused to emit shellenv output: {label} contains an unsafe "
                f"character ({ch!r}) that would break out of its quoted context"
            )


# ---------------------------------------------------------------------------
# Shim directory
# ---------------------------------------------------------------------------


def resolve_shim_dir(*, env: dict[str, str] | None = None) -> Path:
    """Return the shim directory path (pure — does not create it).

    state_dir("trailhead")/bin/
    """
    _env = env if env is not None else dict(os.environ)
    return state_dir("trailhead", env=_env) / "bin"


def create_shims(
    wired_tools: dict[str, Path],
    trailhead_root: str,
    *,
    env: dict[str, str] | None = None,
    pinned_scripts: dict[str, Path] | None = None,
    pinned_options: dict[str, PinnedShimOptions] | None = None,
    sandbox_write_roots: Iterable[Path] | None = None,
    euid: int | None = None,
    group_members: GroupLookup | None = None,
) -> ShimDirResult:
    """Create the trailhead-managed shim directory, one wrapper per tool.

    Args:
        wired_tools:    Mapping of CLI name → absolute path to the tool's bin
                        wrapper (e.g. tools/camp/plugins/camp/bin/camp).
        trailhead_root: Absolute trailhead repo root, hardcoded into each shim.
        env:            Environment dict override for path resolution.
        pinned_scripts: Mapping of CLI name → Python script, for commands that run
                        outside the harness sandbox. Their shim runs the script on
                        the interpreter running this install (symlinks resolved,
                        so a venv's python becomes the base one), isolated with
                        ``-I -S``: nothing the session controls through PATH,
                        PYTHON* variables, cwd, user site or a venv's site-packages
                        can put code in front of it. Such a name need not be in
                        *wired_tools*.
        pinned_options: Mapping of a pinned CLI name → the extra environment that
                        shim carries (``PinnedShimOptions``); a name with no entry
                        gets only the shared pinned environment.
        sandbox_write_roots: Folders a session's sandbox may write; a shim whose options
                        ``pin_code`` is refused code under one. Defaults to
                        ``session_write_roots`` for *env*.
        euid:           The user whose ownership is trusted besides root (the process's
                        effective user by default).
        group_members:  Reads a group's accounts, for a pinned folder or file writable
                        by its group (``read_group_members`` by default).

    Raises:
        ShimDenylistError:    If any name matches the system-binary denylist.
        PathIntegrationError: If the shim dir cannot be created/written.
    """
    pinned_scripts = pinned_scripts or {}
    pinned_options = pinned_options or {}
    for name in [*wired_tools, *pinned_scripts]:
        if name in _SHIM_DENYLIST:
            raise ShimDenylistError(
                f"refused to create shim named {name!r}: matches system-binary "
                f"denylist ({', '.join(sorted(_SHIM_DENYLIST))})"
            )

    shim_dir = resolve_shim_dir(env=env)
    for name, script in pinned_scripts.items():
        if pinned_options.get(name, PinnedShimOptions()).pin_code:
            roots = session_write_roots(env=env) if sandbox_write_roots is None else sandbox_write_roots
            try:
                check_pinned_code(
                    name, Path(trailhead_root), script, Path(os.path.realpath(sys.executable)),
                    write_roots=roots, euid=euid, group_members=group_members,
                )
            except PathIntegrationError as exc:
                removed = _remove_refused_pinned_shims(shim_dir, pinned_scripts, pinned_options)
                if removed:
                    exc.args = (
                        f"{exc}; removed the existing {', '.join(removed)} shim "
                        "so it does not keep running earlier code",
                    )
                raise

    try:
        ensure_dir(shim_dir, mode=0o700)
        shims: dict[str, Path] = {}
        for name, bin_path in wired_tools.items():
            shim_path = shim_dir / name
            shim_path.write_text(_shim_content(name, bin_path, trailhead_root))
            shim_path.chmod(0o700)
            shims[name] = shim_path
        for name, script in pinned_scripts.items():
            shim_path = shim_dir / name
            shim_path.write_text(_pinned_shim_content(name, script, trailhead_root, pinned_options.get(name)))
            shim_path.chmod(0o700)
            shims[name] = shim_path
        _remove_dead_shims(shim_dir, keep=shims)
    except OSError as exc:
        raise PathIntegrationError(f"could not create shim dir at {shim_dir}: {exc}") from exc

    return ShimDirResult(shim_dir=shim_dir, shims=shims)


_MANAGED_SHIM_EXEC = re.compile(r'^# trailhead-managed shim for [^\n]*\n(?:[^\n]*\n)*?exec "([^"]+)" "\$@"$', re.M)


def _remove_dead_shims(shim_dir: Path, *, keep: dict[str, Path]) -> None:
    """Delete the trailhead-managed shims in *shim_dir* whose binary no longer exists.

    Such a shim can only fail, with a bare exec error, so it is removed rather than left on PATH.
    A shim this build wrote (*keep*), a managed shim whose binary still exists, and any file the
    install did not write are left alone.
    """
    for entry in shim_dir.iterdir():
        if entry.name in keep or not entry.is_file() or entry.is_symlink():
            continue
        try:
            match = _MANAGED_SHIM_EXEC.search(entry.read_text())
        except (OSError, UnicodeDecodeError):
            continue
        if match and not os.path.exists(match.group(1)):
            entry.unlink()


def _remove_refused_pinned_shims(
    shim_dir: Path, pinned_scripts: dict[str, Path], pinned_options: dict[str, PinnedShimOptions]
) -> list[str]:
    """Delete the code-pinned shims already in *shim_dir* that a refused build would have rewritten; their names."""
    removed = []
    for name in pinned_scripts:
        if not pinned_options.get(name, PinnedShimOptions()).pin_code:
            continue
        try:
            (shim_dir / name).unlink()
        except OSError:
            continue
        removed.append(name)
    return removed


def _shim_content(name: str, bin_path: Path, trailhead_root: str) -> str:
    """Generate a single bash shim wrapper (TRAILHEAD_ROOT hardcoded)."""
    _reject_unsafe_for_eval(name, label="the shim name")
    _reject_unsafe_for_eval(trailhead_root, label="TRAILHEAD_ROOT")
    _reject_unsafe_for_eval(str(bin_path), label="the shim's target binary path")
    return (
        "#!/usr/bin/env bash\n"
        f"# trailhead-managed shim for {name}\n"
        f'export TRAILHEAD_ROOT="{trailhead_root}"\n'
        f'exec "{bin_path}" "$@"\n'
    )


# What a pinned shim without fixed state folders passes through from the caller: HOME and the
# state-dir variables ``trailhead.paths.state_dir`` consults. Everything else is dropped, including
# the dynamic-loader variables (LD_*, DYLD_*), and PATH is fixed so the ``ps`` it runs on
# macOS is the system one. A shim whose options set ``pass_state_env`` false passes none of them.
_PINNED_SHIM_ENV = ("HOME", "TRAILHEAD_STATE_DIR", "OUTPOST_STATE_DIR", "XDG_STATE_HOME")
_PINNED_SHIM_PATH = "/usr/bin:/bin"


_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")

# What the ``portage-eval`` shim adds: the sandbox marker the command reads to tell a sandboxed
# caller from an excluded one, and the identity and locale the runner needs. XDG_CACHE_HOME is
# deliberately absent. The standard LC_* categories are listed because the shim cannot pass a glob.
EVAL_SHIM_EXTRA_ENV = (
    "SANDBOX_RUNTIME", "USER", "LANG", "TERM", "LC_ALL", "LC_COLLATE", "LC_CTYPE", "LC_MESSAGES",
    "LC_MONETARY", "LC_NUMERIC", "LC_TIME", "LC_PAPER", "LC_NAME", "LC_ADDRESS", "LC_TELEPHONE",
    "LC_MEASUREMENT", "LC_IDENTIFICATION",
)
EVAL_RUNNER_COMMAND = "claude"


def _other_owner(info: os.stat_result, euid: int) -> bool:
    """True when *info* belongs to neither the system (root, and whoever owns ``/``, which is not
    root inside a user namespace) nor the user whose ownership is trusted."""
    return info.st_uid not in (0, os.stat("/").st_uid, euid)


def _group_or_world_writable(info: os.stat_result) -> bool:
    return bool(info.st_mode & (stat.S_IWGRP | stat.S_IWOTH))


GroupLookup = Callable[[int], "tuple[str, list[tuple[str, int]]]"]
"""A group id -> the group's name and its members as ``(account, uid)`` pairs; raises ``KeyError`` or
``OSError`` when they cannot be read."""


def read_group_members(gid: int) -> tuple[str, list[tuple[str, int]]]:
    """The group *gid*'s name and every account in it: those it lists by name, and those whose primary group it
    is. Raises ``KeyError`` when the group, or an account it lists, does not resolve."""
    group = grp.getgrgid(gid)
    members = {name: pwd.getpwnam(name).pw_uid for name in group.gr_mem}
    for account in pwd.getpwall():
        if account.pw_gid == gid:
            members[account.pw_name] = account.pw_uid
    return group.gr_name, sorted(members.items())


def _first_ordinary_uid(platform: str = sys.platform) -> int:
    """The lowest uid an ordinary (human) account gets: below it are the accounts the operating system runs its
    own services as (macOS: under 500, such as ``_mbsetupuser``; elsewhere: under 1000)."""
    return 500 if platform == "darwin" else 1000


def _trusted_account(uid: int, euid: int) -> bool:
    """Root, whoever owns ``/``, the trusted user, or an operating-system service account: none of them is a
    person who could put code in front of the operator that root could not already."""
    return uid in (0, os.stat("/").st_uid, euid) or 0 < uid < _first_ordinary_uid()


def _group_write_refusal(info: os.stat_result, euid: int, lookup: GroupLookup) -> str | None:
    """Why a folder or file writable by its group cannot be trusted, or ``None`` when every account in that
    group is a trusted one."""
    try:
        name, members = lookup(info.st_gid)
    except (KeyError, OSError):
        return f"is writable by group {info.st_gid}, whose members cannot be read"
    others = [account for account, uid in members if not _trusted_account(uid, euid)]
    if others:
        return f"is writable by group {name}, which also holds {', '.join(others)}"
    return None


def resolve_eval_runner(env: dict[str, str], *, euid: int | None = None) -> Path:
    """The absolute path of the eval runner as ``PATH`` in *env* finds it, links left unresolved.

    A link is pinned as found, so a retargeted link (an auto-update replacing the versioned file it
    points at) keeps working. Refuses (``PathIntegrationError`` naming why) a runner that is missing,
    whose path holds a character that would break out of the shim's quoted context, whose link or
    resolved target is owned by another user, or whose target is not an executable file or is
    writable by group or others. These are the rules ``PORTAGE_EVAL_RUNNER`` is held to, but not at
    the same place: the request-time check (``eval_gate.run._runner_override``) validates only the
    path as given, resolved to its target, so the link's own owner is checked here and nowhere
    later. A link's own mode bits carry no permission, so only its owner is checked. *euid* is the
    user whose ownership is trusted besides root (the process's effective user by default).
    """
    euid = os.geteuid() if euid is None else euid
    found = shutil.which(EVAL_RUNNER_COMMAND, path=env.get("PATH"))
    if found is None:
        raise PathIntegrationError(
            f"refused to build the portage-eval shim: no `{EVAL_RUNNER_COMMAND}` on PATH to pin as the eval runner"
        )
    pinned = Path(os.path.abspath(found))
    for ch in _UNSAFE_SHELL_CHARS:
        if ch in str(pinned):
            raise PathIntegrationError(
                f"refused to build the portage-eval shim: the eval runner path {pinned!r} contains an "
                f"unsafe character ({ch!r}) that would break out of the shim's quoted context"
            )
    if pinned.is_symlink() and _other_owner(pinned.lstat(), euid):
        raise PathIntegrationError(
            f"refused to build the portage-eval shim: the eval runner link {pinned} is owned by another user"
        )
    real = Path(os.path.realpath(pinned))
    if not (real.is_file() and os.access(real, os.X_OK)):
        raise PathIntegrationError(
            f"refused to build the portage-eval shim: the eval runner {real} is not an executable file"
        )
    info = real.stat()
    if _group_or_world_writable(info):
        raise PathIntegrationError(
            f"refused to build the portage-eval shim: the eval runner {real} is writable by group or others"
        )
    if _other_owner(info, euid):
        raise PathIntegrationError(
            f"refused to build the portage-eval shim: the eval runner {real} is owned by another user"
        )
    return pinned


def _untrusted_because(
    path: Path, write_roots: tuple[Path, ...], euid: int, lookup: GroupLookup = read_group_members
) -> str | None:
    """Why *path* cannot be trusted as code that runs outside the sandbox, or ``None``.

    The rules ``resolve_eval_runner`` holds a runner to, plus the sandbox's: not under a folder
    the sandbox may write, owned by root or the operator (a link by its own owner, and its target
    by its), and not writable by others. Writable by its group is trusted only when every account in
    that group is root, the operator or an operating-system service account (*lookup* reads the
    group), since only another person in the group could replace it. A sticky folder others can
    write (system temp) is let through here only, since its entries cannot be replaced by anyone
    else; the write roots still refuse it where a session can write it.
    """
    resolved = Path(os.path.realpath(path))
    for root in write_roots:
        if root == resolved or root in resolved.parents or root == path or root in path.parents:
            return f"is under {root}, which a sandboxed session may write"
    try:
        if path.is_symlink() and _other_owner(path.lstat(), euid):
            return "is a link owned by another user"
        info = path.stat()
    except OSError as exc:
        return f"cannot be inspected ({exc.strerror or exc})"
    if _other_owner(info, euid):
        return "is owned by another user"
    if stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_ISVTX:
        return None
    if info.st_mode & stat.S_IWOTH:
        return "is writable by others"
    if info.st_mode & stat.S_IWGRP:
        return _group_write_refusal(info, euid, lookup)
    return None


def check_pinned_code(
    name: str,
    root: Path,
    script: Path,
    interpreter: Path,
    *,
    write_roots: Iterable[Path],
    euid: int | None = None,
    group_members: GroupLookup | None = None,
) -> None:
    """Refuse (``PinnedCodeRefused`` naming the path) to pin shim *name* to code a session could change.

    Checked: the repository *root*, every folder on the way to it and to *script* (as written and
    where they resolve), every file and folder of the ``trailhead`` package under *root* (what the
    script imports), *script*, and *interpreter* with every folder on the way to it. Each must pass
    ``_untrusted_because`` against *write_roots*, the folders the sandbox may write; *group_members*
    reads a group's accounts (``read_group_members`` by default).
    """
    euid = os.geteuid() if euid is None else euid
    lookup = read_group_members if group_members is None else group_members
    roots = tuple(Path(os.path.realpath(r)) for r in write_roots)
    seen: set[Path] = set()

    def check(path: Path) -> None:
        if path in seen:
            return
        seen.add(path)
        why = _untrusted_because(path, roots, euid, lookup)
        if why is not None:
            raise PinnedCodeRefused(f"refused to build the {name} shim: {path} {why}")

    def check_chain(path: Path, *, as_written: bool) -> None:
        forms = [Path(os.path.abspath(path)), Path(os.path.realpath(path))] if as_written else [
            Path(os.path.realpath(path))
        ]
        for form in forms:
            for step in (form, *form.parents):
                check(step)

    check_chain(root, as_written=True)
    check_chain(script, as_written=True)
    package = root / "trailhead"
    if package.is_dir():
        for folder, folders, files in os.walk(package):
            for entry in (*folders, *files):
                check(Path(folder) / entry)
    check_chain(interpreter, as_written=False)


def _pinned_shim_content(
    name: str, script: Path, trailhead_root: str, options: PinnedShimOptions | None = None
) -> str:
    """A ``/bin/bash -p`` shim running *script* on this process's interpreter, isolated.

    The shell and ``/usr/bin/env`` are named by absolute path, so neither is looked up
    through PATH. ``-p`` (privileged mode) makes bash ignore ``BASH_ENV``, ``ENV``,
    ``SHELLOPTS``, ``BASHOPTS`` and exported functions, so no variable the session
    sets on the command runs code in the shell before its one line; ``/bin/sh`` would
    not do on macOS, where it is bash honouring ``SHELLOPTS``. The interpreter starts
    from an empty environment carrying only ``_PINNED_SHIM_ENV`` (when set, and unless the
    options fix the state folders instead) and a fixed PATH, so a loader variable the session exported cannot reach it.
    *options* adds names passed through when set and values fixed at build time, for the one
    shim that needs them.
    """
    options = options or PinnedShimOptions()
    interpreter = os.path.realpath(sys.executable)
    for label, value in (
        ("the shim name", name),
        ("TRAILHEAD_ROOT", trailhead_root),
        ("the shim's script path", str(script)),
        ("the shim's interpreter path", interpreter),
    ):
        _reject_unsafe_for_eval(value, label=label)
    fixed = []
    for var, value in options.fixed_env.items():
        if not _ENV_NAME.match(var):
            raise PathIntegrationError(f"refused to build the shim: {var!r} is not a variable name")
        _reject_unsafe_for_eval(value, label=f"the shim's {var}")
        fixed.append(f'{var}="{value}"')
    state_vars = _PINNED_SHIM_ENV if options.pass_state_env else ()
    passed = [f'${{{var}:+{var}="${var}"}}' for var in (*state_vars, *options.extra_env)]
    assignments = " ".join([f'PATH="{_PINNED_SHIM_PATH}"', f'TRAILHEAD_ROOT="{trailhead_root}"', *fixed, *passed])
    recheck = _recheck_lines(name, trailhead_root, script, interpreter) if options.pin_code else ""
    return (
        "#!/bin/bash -p\n"
        f"# trailhead-managed shim for {name}\n"
        f"{recheck}"
        f'exec /usr/bin/env -i {assignments} "{interpreter}" -I -S "{script}" "$@"\n'
    )


_DIGEST_COMMANDS = (("/usr/bin/sha256sum",), ("/usr/bin/shasum", "-a", "256"))


def _recheck_lines(name: str, trailhead_root: str, script: Path, interpreter: str) -> str:
    """Shell lines that refuse (exit 2, message on stderr only) when the checkout root, *script* or
    *interpreter* is not what this shim was built from.

    The root is compared by where it resolves; the script and the interpreter by the SHA-256 of their
    contents, taken now and compared with a stock tool at each run (``sha256sum``, or ``shasum`` on macOS).
    """
    command = next((c for c in _DIGEST_COMMANDS if os.access(c[0], os.X_OK)), None)
    if command is None:
        raise PathIntegrationError(f"refused to build the {name} shim: no sha256sum or shasum to re-check it with")
    real_root = os.path.realpath(trailhead_root)
    _reject_unsafe_for_eval(real_root, label="the checkout root's resolved path")
    digests = {}
    for label, path in (("script", str(script)), ("interpreter", interpreter)):
        try:
            digests[label] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError as exc:
            raise PathIntegrationError(
                f"refused to build the {name} shim: cannot read {path} ({exc.strerror})"
            ) from exc
    return (
        "unset CDPATH\n"
        f"_digest() {{ local out; out=$({' '.join(command)} < \"$1\" 2>/dev/null) && printf '%s' \"${{out%% *}}\"; }}\n"
        f"_changed() {{ printf '%s\\n' \"{name}: $1 changed since trailhead install pinned it; "
        "run trailhead update\" >&2; exit 2; }\n"
        f'[ "$(cd -P -- "{real_root}" 2>/dev/null && pwd -P)" = "{real_root}" ] || _changed "{trailhead_root}"\n'
        f'[ "$(_digest "{script}")" = "{digests["script"]}" ] || _changed "{script}"\n'
        f'[ "$(_digest "{interpreter}")" = "{digests["interpreter"]}" ] || _changed "{interpreter}"\n'
    )


# ---------------------------------------------------------------------------
# camp() cd-wrapper (validated across bash, zsh, and fish)
# ---------------------------------------------------------------------------
#
# shellenv emits a `camp()` shell function so `camp remove`/`camp rm` (run from
# inside a workspace) drops the parent shell back into the group's
# first-member repo — with NO subshell. `camp new` is a plain pass-through:
# the door already hands the terminal to a tmux session rooted at the new
# workspace, so there is nothing left to `cd` for, and capturing its stdout
# would break the door's own interactivity test (stdout must stay a tty).
# Design notes (binding):
#   - `command camp` (not bare `camp`) avoids PATH recursion into this wrapper.
#   - The function runs in the CURRENT shell (brace body, not a `( … )` subshell),
#     so the `cd` reaches the user's interactive shell. Only the stdout capture
#     `$( … )` runs in a subshell; the `cd` itself does not.
#   - cd is quote-safe: bash/zsh `cd -- "$p"`; fish `cd -- $p` (fish cmd-sub splits
#     on newlines, not spaces, so a one-line path-with-spaces is a single element).
#   - The intercepted verbs are remove|rm — BOTH spellings, because the wrapper
#     sees the raw token; alias→canonical resolution happens inside the CLI.
#     The command prints a cd target as its ONLY stdout line (or, for remove
#     outside the workspace / any failure, nothing — empty capture means no cd,
#     so the shell stays put).
#   - The CAMP_SHELL_INTEGRATION marker is exported ONLY around the intercepted
#     camp INVOCATION (remove|rm) so the handler suppresses its bare-binary
#     shellenv nudge; every other verb, including `new`, passes through with NO
#     marker.
#   - bash gets that scoping free from its `VAR=val cmd` prefix assignment. fish
#     cannot use `env VAR=val command camp` (env would try to exec a binary
#     literally named `command`), and a bare `set -lx` in the case body would stay
#     exported for the REST of the function — so fish wraps just the invocation in
#     a `begin … end` block and scopes the `set -lx` to that block.
#
# These are LITERAL shell snippets: never let Python interpolate $ / {} here.

_CAMP_WRAPPER_POSIX = """\
camp() {
    case "$1" in
        remove|rm)
            local p
            p="$(CAMP_SHELL_INTEGRATION=1 command camp "$@")" || return $?
            if [ -n "$p" ]; then
                cd -- "$p" || return $?
            fi
            ;;
        *)
            command camp "$@"
            ;;
    esac
}
"""

_CAMP_WRAPPER_FISH = """\
function camp
    switch "$argv[1]"
        case remove rm
            set -l p
            begin
                set -lx CAMP_SHELL_INTEGRATION 1
                set p (command camp $argv)
            end
            set -l rc $status
            if test $rc -ne 0
                return $rc
            end
            if test -n "$p"
                cd -- $p
            end
        case '*'
            command camp $argv
    end
end
"""


# ---------------------------------------------------------------------------
# shellenv (brew-style)
# ---------------------------------------------------------------------------


def detect_shell(env: dict[str, str] | None = None) -> str:
    """Detect the shell from $SHELL basename. Returns fish | zsh | bash (default bash)."""
    _env = env if env is not None else dict(os.environ)
    name = Path(_env.get("SHELL", "")).name.lower()
    if name in ("fish", "zsh"):
        return name
    return "bash"


def shellenv_lines(
    *,
    shell: str | None = None,
    env: dict[str, str] | None = None,
    trailhead_root: str | None = None,
) -> str:
    """Return the shell-eval lines that put the trailhead CLIs on PATH.

    Mirrors ``brew shellenv``: exports ``TRAILHEAD_ROOT`` and prepends the shim
    dir to PATH.  The user adds ``eval "$(.../bin/trailhead shellenv)"`` to their
    shell profile.

    Args:
        shell:          Override shell (fish|zsh|bash); defaults to $SHELL detection.
        env:            Environment dict for path resolution + shell detection.
        trailhead_root: Repo root to export; defaults to the repo containing this file.

    Returns:
        A newline-terminated string of shell statements.
    """
    _env = env if env is not None else dict(os.environ)
    _shell = shell or detect_shell(_env)
    shim_dir = resolve_shim_dir(env=_env)
    root = trailhead_root or str(repo_root())

    _reject_unsafe_for_eval(root, label="TRAILHEAD_ROOT")
    _reject_unsafe_for_eval(str(shim_dir), label="the shim directory path")

    if _shell == "fish":
        lines = [
            f'set -gx TRAILHEAD_ROOT "{root}";',
            f'fish_add_path "{shim_dir}";',
        ]
        wrapper = _CAMP_WRAPPER_FISH
    else:
        lines = [
            f'export TRAILHEAD_ROOT="{root}";',
            f'export PATH="{shim_dir}:$PATH";',
        ]
        wrapper = _CAMP_WRAPPER_POSIX

    trailhead_fn = _trailhead_function(root, shell=_shell)
    return "\n".join(lines) + "\n" + wrapper + trailhead_fn


def _trailhead_function(root: str, *, shell: str) -> str:
    """Return the per-shell `trailhead` function snippet, or "" when
    ``<root>/bin/trailhead`` isn't an executable file (e.g. a non-editable
    pip install with no checkout alongside it) — output stays eval-valid
    either way.

    The function is self-refreshing: it always invokes the checkout the
    profile's shellenv line currently points at, re-resolved at every shell
    startup — never install-time state.
    """
    if not trailhead_bin_executable(root):
        return ""

    target = str(Path(root) / "bin" / "trailhead")
    _reject_unsafe_for_eval(target, label="the trailhead binary path")

    if shell == "fish":
        return f'\nfunction trailhead\n    "{target}" $argv\nend\n'
    return f'\ntrailhead() {{\n    "{target}" "$@"\n}}\n'
