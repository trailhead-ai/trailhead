"""Install provenance stamp — the durable pointer from an install back to its
source checkout.

`${CLAUDE_PLUGIN_ROOT}` inside a plugin-declared hook resolves to the
COMPOSED destination, never the source checkout it was composed from
(trailhead/wire.py's compose-then-promote path always copies). This module is
the only durable pointer back the other way: `trailhead install` writes a
stamp as JSON under `state_dir("trailhead")`, and a later SessionStart hook
reads it through `read_stamp()` to find the checkout to probe for updates.

The stamp records ONLY what cannot be re-derived from the checkout itself:
the checkout path (a process running outside the checkout has no other way
to find it) and the HEAD sha that was actually wired (an install snapshots
the plugin trees rather than pointing at them, so the wired sha diverges
from the checkout's HEAD once the checkout is pulled without re-running
install). The tracked upstream branch and the `origin` URL are read live
from the checkout at check time — deriving them keeps every value that
reaches a git argv position sourced from git itself rather than from a
rewritable file.

`read_stamp()` is the ONLY sanctioned way to consume the stamp: it validates
the stamped checkout path against a confinement root (the user's home, or
`USERPROFILE` on Windows, by default) before returning anything, because a
rewritten stamp file is otherwise a lever to redirect a later consumer's exec
anywhere on disk, and it requires `sha` to be exactly 40 hex characters — the
one stamped value that reaches git as a bare positional, and a shape that can
never be parsed as an option. A path outside the root, or a malformed `sha`,
reads as no stamp at all; `read_stamp_with_reason()` additionally reports WHY
a present-but-rejected stamp was refused, distinguishing that case from a
genuinely absent one.

The stamp also carries the outcome of the last update check (`record_check_
outcome`) — ok / behind / unanswerable, plus a redacted reason and a
timestamp — so a persistently failing check is discoverable (via `trailhead
doctor`) instead of being silently indistinguishable from "up to date".

Writes are atomic (temp file in the same directory + `os.replace`): a crash
mid-write can only ever lose the write in flight, never truncate the stamp
already on disk.

Hermeticity: `env` is threaded through every function so tests never touch a
real state dir or a real git checkout; git itself is injected via `runner`
(same shape as `install.run_lore_init`'s runner — a callable(args, **kw) ->
CompletedProcess-like object).
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from trailhead.paths import ensure_dir, state_dir

STAMP_FILENAME = "provenance.json"


class GitProbeError(Exception):
    """Raised when a checkout's HEAD sha cannot be resolved (e.g. no commits,
    or not a git checkout at all)."""


def stamp_path(*, env: dict[str, str] | None = None) -> Path:
    """Return the provenance stamp path: state_dir("trailhead")/provenance.json."""
    _env = env if env is not None else dict(os.environ)
    return state_dir("trailhead", env=_env) / STAMP_FILENAME


# ---------------------------------------------------------------------------
# Credential redaction
# ---------------------------------------------------------------------------

# URL-form credentials: https://user:token@host/... or https://token@host/...
# (the bare-token form, no colon) or ssh://user@host/... -> scheme://***@host/...
_URL_CRED_RE = re.compile(r"((?:https?|ssh)://)[^/@\s]+@")
# SCP-shorthand user@host: form: git@github.com:org/repo.git -> ***@github.com:org/repo.git
_SCP_CRED_RE = re.compile(r"\b[\w.\-]+@(?=[\w.\-]+:)")


def redact_credentials(text: str) -> str:
    """Strip embedded credentials from *text* before it is ever persisted.

    Covers every form a git remote URL can carry a secret in: HTTPS/SSH
    basic-auth (``https://user:token@host/...``), the bare-token HTTPS form
    with no colon (``https://token@host/...``), and the SCP ``user@host:``
    shorthand, where the "user" segment is sometimes itself a token.
    """
    text = _URL_CRED_RE.sub(r"\1***@", text)
    text = _SCP_CRED_RE.sub("***@", text)
    return text


# ---------------------------------------------------------------------------
# Git probing (injectable runner)
# ---------------------------------------------------------------------------


def _default_runner():
    """Build the default injectable git runner.

    Shared with `trailhead.update`, which imports it rather than restating it,
    so both modules invoke git through exactly one code path.
    """

    def runner(args, **kw):
        return subprocess.run(args, **kw)

    return runner


# Files inside a checkout's git directory that make git read another
# directory's config, hooks, attributes or objects. A sandboxed session that can
# write the checkout's .git can plant one; none is part of an ordinary clone.
# A zero-byte regular file at `config.worktree` or `objects/info/alternates` is
# tolerated: an empty `alternates` names no other object store and an empty
# `config.worktree` sets nothing, and the Claude sandbox leaves exactly such
# placeholders in every repository whose `.git` a session may write. A symlink,
# a directory or a non-empty file at either name, and any `commondir`, still
# redirect.
_GIT_DIR_REDIRECTS = ("commondir", "config.worktree", "objects/info/alternates")
_EMPTY_FILE_TOLERATED = frozenset({"config.worktree", "objects/info/alternates"})


def _is_empty_regular_file(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size == 0


def git_dir_redirect(checkout: Path) -> str | None:
    """What makes the checkout's git directory untrustworthy, or None.

    A `.git` that is a symlink (or any non-directory) is itself a redirect;
    otherwise the first redirecting entry present inside it (an empty regular
    `config.worktree` or `objects/info/alternates` is not one). A missing `.git`
    is not reported here: git fails on it by itself.
    """
    git_dir = checkout / ".git"
    if os.path.lexists(git_dir) and (git_dir.is_symlink() or not git_dir.is_dir()):
        return ".git"
    for name in _GIT_DIR_REDIRECTS:
        entry = git_dir / name
        if not os.path.lexists(entry):
            continue
        if name in _EMPTY_FILE_TOLERATED and _is_empty_regular_file(entry):
            continue
        return name
    return None


#: Variables that point git at another repository or inject config from outside
#: the user's files; none may reach the read of system and global config.
_GIT_REDIRECTS = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_CONFIG_PARAMETERS",
)


def read_credential_config(
    checkout: Path, env: dict[str, str], *, timeout: int
) -> list[tuple[str, str]]:
    """The `credential.*` entries of system then global config, in git's order.

    Each scope is read with `--system` / `--global`, which never open a
    repository's config, so the checkout's `.git/config` cannot contribute.
    git runs from the checkout with `GIT_DIR` / `GIT_COMMON_DIR` pinned to its
    `.git`, so `includeIf` conditions are judged against the checkout the way
    the real call judges them; the other variables that point git at a
    repository or inject config are dropped from the environment. Includes are
    followed. A key written without a value is forwarded as `true`, the meaning
    git gives it. A scope git cannot read contributes nothing.
    """
    git_dir = str(checkout / ".git")
    read_env = {k: v for k, v in env.items() if k not in _GIT_REDIRECTS}
    read_env.update(GIT_DIR=git_dir, GIT_COMMON_DIR=git_dir)
    entries: list[tuple[str, str]] = []
    for scope in ("--system", "--global"):
        try:
            proc = subprocess.run(
                ["git", "-C", str(checkout), "config", scope, "--list", "-z", "--includes"],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=read_env,
            )
        except (subprocess.TimeoutExpired, OSError, UnicodeDecodeError):
            continue
        if proc is None or proc.returncode != 0:
            continue
        for item in (proc.stdout or "").split("\0"):
            key, separator, value = item.partition("\n")
            if key.startswith("credential."):
                # A key written without `=` has no newline separator; git reads it
                # as true, while an explicit empty value reads as false.
                entries.append((key, value if separator else "true"))
    return entries


#: Config every pinned call carries, after the credential entries. Hooks and the
#: fsmonitor program never run, and the generic `http.*` settings that decide
#: where a request goes and how it is verified are fixed to a direct, verified
#: connection whatever a generic value in the checkout's `.git/config` says (an
#: empty value resets a list). URL-scoped keys (`http.<url>.*`) and
#: `remote.*.proxy` there are not covered: git's URL matching still prefers them.
_PINNED_CONFIG = (
    ("core.hooksPath", os.devnull),
    ("core.fsmonitor", "false"),
    ("http.curloptResolve", ""),
    ("http.sslVerify", "true"),
    ("http.extraHeader", ""),
)

#: Without `http.proxy`, git leaves the proxy to libcurl, which reads these
#: variables (the one it uses depends on the remote's scheme). Any value of
#: `http.proxy`, the empty one included, replaces them.
_PROXY_ENVIRONMENT = ("http_proxy", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")


def _pinned_config(env: dict[str, str]) -> tuple[tuple[str, str], ...]:
    """`_PINNED_CONFIG`, plus `http.proxy` pinned empty (no proxy) unless the
    environment carries a proxy for git to use, which the pin would disable."""
    if any(env.get(name) for name in _PROXY_ENVIRONMENT):
        return _PINNED_CONFIG
    return (*_PINNED_CONFIG, ("http.proxy", ""))


#: The git subcommands whose run gets the user's credential config: the ones the
#: update check and the update itself use to open a connection to a remote.
_CREDENTIAL_SUBCOMMANDS = frozenset({"fetch"})


def run_pinned_git(
    checkout: Path,
    *args: str,
    runner,
    timeout: int = 10,
    env: dict[str, str] | None = None,
    redirect_check=None,
    credential_reader=None,
):
    """Run git against the checkout's own git directory, or not at all.

    The update check and the provenance stamp run unattended with the user's
    authority, so git must read only the checkout's own `.git`: a redirect
    planted there (see `git_dir_redirect`; an empty regular `config.worktree` or
    `objects/info/alternates` is not one) makes the call refuse (returns None, as
    for an unavailable git, so a caller that must tell the two apart asks
    `git_dir_redirect` itself); otherwise the git and common directories are
    pinned to it, replacement refs are ignored (a planted `refs/replace` entry
    would otherwise swap the commit a ref names for another's tree), and system
    and global config are not read by the call itself. Hooks, the fsmonitor
    program, and the generic `http.*` settings that decide where a request goes
    and how it is verified (`_PINNED_CONFIG`: resolve overrides, extra headers,
    TLS verification, and an empty proxy when the environment carries none) are
    fixed by environment config entries appended to any the environment already
    carries. A proxy in the environment (`_PROXY_ENVIRONMENT`) is left to git,
    which uses it only while `http.proxy` has no value.

    Trust model: this relies on the session sandbox mounting the checkout's
    `.git/config` read-only, and on the process environment, which already
    chooses the git binary and may itself carry config (`GIT_CONFIG_PARAMETERS`).
    Both are trusted. The pins fix the generic keys; URL-scoped keys
    (`http.<url>.*`), `remote.*.proxy`, the remote URL and `url.*.insteadOf`
    rewrites in the checkout's `.git/config` still win by git's URL matching and
    are not pinned, as the code fetched through them is trusted too.

    Every call opens with an empty `credential.helper =` reset. Config from the
    environment ranks after the checkout's local config, so the reset drops any
    helper the checkout's `.git/config` carries, including for a local command
    that fetches lazily. For `fetch` (`_CREDENTIAL_SUBCOMMANDS`) the
    `credential.*` entries of the user's system and global config are also read
    (`read_credential_config`, or the injected `credential_reader`) and passed as
    environment config after the reset; other subcommands read no credential
    config. The checkout's own config is never a source of credential settings.
    Forwarded values appear in the git child's environment as
    `GIT_CONFIG_KEY_n` / `GIT_CONFIG_VALUE_n`.
    """
    check = redirect_check if redirect_check is not None else git_dir_redirect
    if check(checkout) is not None:
        return None
    git_dir = str(checkout / ".git")
    base = dict(env if env is not None else os.environ)
    try:
        count = int(base.get("GIT_CONFIG_COUNT", "0"))
    except ValueError:
        count = 0
    credentials: list[tuple[str, str]] = [("credential.helper", "")]
    if args[:1] and args[0] in _CREDENTIAL_SUBCOMMANDS:
        read_credentials = credential_reader if credential_reader is not None else read_credential_config
        credentials.extend(read_credentials(checkout, base, timeout=timeout))
    for i, (key, value) in enumerate(credentials):
        base[f"GIT_CONFIG_KEY_{count + i}"] = key
        base[f"GIT_CONFIG_VALUE_{count + i}"] = value
    count += len(credentials)
    # Config passed through the environment outranks every config file, and
    # leaves the argv shape the callers and their tests rely on unchanged.
    pins = _pinned_config(base)
    for i, (key, value) in enumerate(pins):
        base[f"GIT_CONFIG_KEY_{count + i}"] = key
        base[f"GIT_CONFIG_VALUE_{count + i}"] = value
    base.update(
        {
            "GIT_DIR": git_dir,
            "GIT_COMMON_DIR": git_dir,
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_COUNT": str(count + len(pins)),
        }
    )
    try:
        return runner(
            ["git", "-C", str(checkout), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=base,
        )
    except (subprocess.TimeoutExpired, OSError, UnicodeDecodeError):
        return None


def _probe_head_sha(checkout: Path, *, runner) -> str:
    """Return *checkout*'s HEAD sha.

    Raises GitProbeError if HEAD can't be resolved (including a refused,
    redirected git directory) — deliberately fatal to the *stamp write*, not to
    the install: the caller (`write_stamp`) turns this into a warning rather
    than an install failure.
    """
    sha_proc = run_pinned_git(checkout, "rev-parse", "HEAD", runner=runner)
    if sha_proc is None:
        raise GitProbeError(f"could not resolve HEAD for {checkout}: git refused or unavailable")
    sha = (sha_proc.stdout or "").strip()
    if sha_proc.returncode != 0 or len(sha) != 40:
        raise GitProbeError(
            f"could not resolve HEAD for {checkout}: {(sha_proc.stderr or '').strip()}"
        )
    return sha


# ---------------------------------------------------------------------------
# Atomic JSON write
# ---------------------------------------------------------------------------


def _atomic_write_json(path: Path, data: dict, *, prefix: str = ".provenance-") -> None:
    """Write *data* to *path* as JSON, atomically.

    Writes to a temp file named *prefix* in the SAME directory (so the final
    `os.replace` is a same-filesystem rename, never a cross-device copy), then
    replaces *path* in one step. A failure at any point before the replace
    leaves *path* completely untouched — the previous file, if any, survives
    intact. Shared with `trailhead.update`, which passes its own *prefix* for
    the freshness stamp it writes into the same state dir.
    """
    ensure_dir(path.parent, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _now_iso() -> str:
    """The one UTC timestamp format every trailhead state file is written in."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def write_stamp(checkout: Path, *, env: dict[str, str] | None = None, runner=None) -> str | None:
    """Write the provenance stamp recording *checkout* as the install source.

    Overwrites any existing stamp (idempotent — a re-run always reflects the
    checkout's current HEAD, never appends).

    Returns a human-readable warning string, and writes NOTHING, if the
    checkout's HEAD can't be resolved — this is deliberately a warning the caller may surface, never
    a raised error: an install must succeed even when provenance can't be
    recorded. This covers a raised ``GitProbeError`` (git ran but its output
    didn't resolve) as well as git being entirely unavailable (``OSError``)
    or timing out (``TimeoutExpired``) — neither may escape and fail an
    install whose wiring already succeeded.
    """
    _env = env if env is not None else dict(os.environ)
    _runner = runner if runner is not None else _default_runner()

    try:
        sha = _probe_head_sha(checkout, runner=_runner)
    except (GitProbeError, OSError, subprocess.TimeoutExpired) as exc:
        return f"could not record install provenance for {checkout}: {exc}"

    stamp = {
        "checkout": str(checkout),
        "sha": sha,
        "wired_at": _now_iso(),
        "last_check": None,
    }
    _atomic_write_json(stamp_path(env=_env), stamp)
    return None


_SHA_RE = re.compile(r"\A[0-9a-f]{40}\Z")


def read_stamp(
    *, env: dict[str, str] | None = None, confine_root: Path | str | None = None
) -> dict | None:
    """Return the provenance stamp, or None if absent, malformed, or its
    stamped checkout path resolves outside the confinement root.

    Never raises: any read/parse failure — missing file, garbage bytes,
    wrong shape, a malformed `sha` — reads as `None`. The
    checkout confinement is the one check every consumer relies on: nothing
    outside `confine_root` (the user's home directory by default) is ever
    returned, because a later consumer execs out of this path. Confinement
    fails CLOSED: if `confine_root` isn't given and neither `HOME` nor
    `USERPROFILE` is set either, there is no root to confine against, so the
    stamp reads as absent rather than unconfined.

    A caller that needs to tell "no stamp was ever written" apart from "a
    stamp exists but was rejected" (e.g. to report the difference in
    `trailhead doctor` or an `--check` failure reason) should call
    `read_stamp_with_reason` instead.
    """
    data, _reason = read_stamp_with_reason(env=env, confine_root=confine_root)
    return data


def read_stamp_with_reason(
    *, env: dict[str, str] | None = None, confine_root: Path | str | None = None
) -> tuple[dict | None, str | None]:
    """Return `(stamp, rejected_reason)`.

    `rejected_reason` is `None` whenever the stamp is entirely absent (no
    file on disk) OR fully valid (`stamp` is returned). It is a short,
    human-readable string ONLY when a stamp file exists on disk but was
    rejected — malformed JSON, missing/wrong-typed fields, a malformed
    `sha`, or a checkout path outside the confinement root — so a
    caller can tell "never installed" apart from "installed, but the stamp
    is unusable" (a distinction that matters because the latter is a sign
    something is actively wrong, not merely unset).
    """
    _env = env if env is not None else dict(os.environ)
    path = stamp_path(env=_env)

    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None, None

    try:
        data = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError):
        return None, "the provenance stamp is not valid JSON"

    if not isinstance(data, dict):
        return None, "the provenance stamp is not a JSON object"

    required = ("checkout", "sha", "wired_at")
    if not all(isinstance(data.get(k), str) and data.get(k) for k in required):
        return None, "the provenance stamp is missing required fields"

    # `sha` is the one stamped value that reaches git as a bare positional
    # (`_extract_changelog_delta`'s `git diff`). A real git sha is always
    # exactly 40 hex characters, which can never start with `-`; anything
    # else — including an option like `--output=<path>`,
    # which `git diff` would otherwise happily execute as a write target — is
    # rejected outright rather than merely checked for a leading dash, closing
    # the whole option-shape class for this field rather than one example of it.
    if not _SHA_RE.match(data["sha"]):
        return None, "the provenance stamp's sha field is not a 40-character hex sha"

    if confine_root is None:
        home = _env.get("HOME") or _env.get("USERPROFILE")
        if not home:
            return None, "no confinement root available (HOME/USERPROFILE unset)"
        confine_root = Path(home)

    try:
        Path(data["checkout"]).resolve().relative_to(Path(confine_root).resolve())
    except (ValueError, OSError):
        return None, "the provenance stamp's checkout path is outside the confinement root"

    return data, None


def record_check_outcome(
    outcome: str, *, reason: str | None = None, env: dict[str, str] | None = None
) -> None:
    """Record the outcome of the last update check onto the existing stamp.

    `outcome` is one of "ok" / "behind" / "unanswerable". `reason` (when a
    check failed or was inconclusive) is redacted of embedded credentials
    BEFORE it is written — it must never round-trip a live secret back out
    through `read_stamp` or `trailhead doctor`.

    A missing stamp is not an error here — the last-check field is set on
    whatever is on disk (an empty dict if nothing has been written yet), so
    callers never need to sequence this after `write_stamp`.
    """
    _env = env if env is not None else dict(os.environ)
    path = stamp_path(env=_env)

    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            data = {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        data = {}

    data["last_check"] = {
        "outcome": outcome,
        "reason": redact_credentials(reason) if reason else None,
        "checked_at": _now_iso(),
    }
    _atomic_write_json(path, data)


def remove_stamp(*, env: dict[str, str] | None = None) -> None:
    """Remove the provenance stamp file, if present. Never raises on absence."""
    _env = env if env is not None else dict(os.environ)
    path = stamp_path(env=_env)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
