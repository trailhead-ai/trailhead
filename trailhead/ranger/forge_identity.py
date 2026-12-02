"""The bot identity an account's forge reads and pushes run as.

The identity (a login and a fine-grained token) lives in one JSON file, 0600, in a 0700
directory under Outpost's state directory: ``outpost_state()/forge-identity/<account>/identity.json``.
That whole state directory is the ``token-store`` role every hub and ritual session is
read-denied, so no launched session can read it. A directory that is a symlink is refused, so
a write can never be redirected out of the store.

The token reaches gh only through a config directory (``GH_CONFIG_DIR`` holding a 0600
``hosts.yml``), never argv and never an environment variable: :func:`bot_runner` wraps a
runner so every call it makes carries that directory, and removes the directory afterwards.
Ambient gh tokens in the caller's environment are dropped so they cannot outrank the bot's.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from trailhead.launch_profile import outpost_state, validate_account
from trailhead.vcs import runner as rp

FORGE_IDENTITY_DIR = "forge-identity"
IDENTITY_FILE = "identity.json"
GH_HOST = "github.com"
GH_HOSTS_FILE = "hosts.yml"
MAX_IDENTITY_BYTES = 16 * 1024

_LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}(\[bot\])?")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_.-]+")
AMBIENT_GH_TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")


class ForgeIdentityError(Exception):
    """The identity is absent, malformed, or cannot be stored; the message names the fix."""


@dataclass(frozen=True)
class ForgeIdentity:
    login: str
    token: str = field(repr=False)


def set_command(account: str) -> str:
    return f"ranger forge-identity set --account {account} --login <bot>"


def identity_dir(
    account: str, *, env: dict[str, str] | None = None, platform: str | None = None
) -> Path:
    validate_account(account)
    return outpost_state(env=env, platform=platform) / FORGE_IDENTITY_DIR / account


def identity_path(
    account: str, *, env: dict[str, str] | None = None, platform: str | None = None
) -> Path:
    return identity_dir(account, env=env, platform=platform) / IDENTITY_FILE


def _private_dir(path: Path) -> None:
    for directory in (path.parent, path):
        if directory.is_symlink():
            raise ForgeIdentityError(f"{directory} is a symlink; refusing to store the identity through it")
    try:
        path.mkdir(parents=True, exist_ok=True)
        path.parent.chmod(0o700)
        path.chmod(0o700)
    except OSError as exc:
        raise ForgeIdentityError(f"{path}: cannot create the identity directory: {exc}") from exc


def write_forge_identity(
    account: str,
    login: str,
    token: str,
    *,
    env: dict[str, str] | None = None,
    platform: str | None = None,
) -> Path:
    """Store *login* and *token* for *account*, replacing any earlier identity."""
    if not _LOGIN_RE.fullmatch(login):
        raise ForgeIdentityError(f"login {login!r} is not a forge login (letters, digits and hyphens)")
    if not token.strip():
        raise ForgeIdentityError(
            f"no token on stdin; pipe it in: printf %s \"$TOKEN\" | {set_command(account).replace('<bot>', login)}"
        )
    if not _TOKEN_RE.fullmatch(token):
        raise ForgeIdentityError("the token has characters a forge token never holds; paste only the token")
    directory = identity_dir(account, env=env, platform=platform)
    _private_dir(directory)
    final = directory / IDENTITY_FILE
    tmp = directory / f".{IDENTITY_FILE}.tmp"
    try:
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps({"login": login, "token": token}) + "\n")
        os.replace(tmp, final)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ForgeIdentityError(f"{final}: cannot write the identity: {exc.strerror or exc}") from exc
    return final


def _read_private(path: Path, account: str) -> str:
    """The identity file's text, read only when it is a private regular file in a private directory.

    Nothing is followed: the directory and the file are lstat'ed first, and the open refuses a
    symlink and never blocks on a FIFO.
    """
    remedy = f"run {set_command(account)} with the token on stdin, or chmod the directory 700 and the file 600"
    directory = path.parent
    for node, kind, mode in ((directory, "directory", 0o700), (path, "file", 0o600)):
        info = node.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ForgeIdentityError(f"{node} is a symlink; refusing to read the identity through it; {remedy}")
        if kind == "file" and not stat.S_ISREG(info.st_mode):
            raise ForgeIdentityError(f"{node} is not a regular file; {remedy}")
        if kind == "directory" and not stat.S_ISDIR(info.st_mode):
            raise ForgeIdentityError(f"{node} is not a directory; {remedy}")
        if info.st_uid != os.getuid():
            raise ForgeIdentityError(f"{node} is not owned by the current user; {remedy}")
        if stat.S_IMODE(info.st_mode) != mode:
            raise ForgeIdentityError(f"{node} has mode {stat.S_IMODE(info.st_mode):04o}, not {mode:04o}; {remedy}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(MAX_IDENTITY_BYTES + 1)
    if len(data) > MAX_IDENTITY_BYTES:
        raise ForgeIdentityError(f"{path} is larger than {MAX_IDENTITY_BYTES} bytes; {remedy}")
    return data.decode("utf-8", "replace")


def read_forge_identity(
    account: str, *, env: dict[str, str] | None = None, platform: str | None = None
) -> ForgeIdentity:
    """The stored identity for *account*; the plain reader the CLI and the build role share."""
    path = identity_path(account, env=env, platform=platform)
    try:
        text = _read_private(path, account)
    except FileNotFoundError:
        raise ForgeIdentityError(
            f"no forge identity is stored for account {account!r}; run {set_command(account)} "
            "with the token on stdin"
        )
    except OSError as exc:
        raise ForgeIdentityError(f"{path}: cannot read the identity: {exc.strerror or exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("login"), str)
        or not isinstance(data.get("token"), str)
        or not data["token"]
    ):
        raise ForgeIdentityError(
            f"{path}: malformed forge identity; run {set_command(account)} again with the token on stdin"
        )
    if not _LOGIN_RE.fullmatch(data["login"]) or not _TOKEN_RE.fullmatch(data["token"]):
        raise ForgeIdentityError(
            f"{path}: the stored identity holds a login or token a forge would not issue; "
            f"run {set_command(account)} again with the token on stdin"
        )
    return ForgeIdentity(login=data["login"], token=data["token"])


def gh_hosts_yml(identity: ForgeIdentity) -> str:
    """The ``hosts.yml`` text that authenticates gh as *identity* on github.com."""
    return (
        f'{GH_HOST}:\n    user: "{identity.login}"\n    oauth_token: "{identity.token}"\n'
        "    git_protocol: https\n"
    )


def write_gh_config(directory: Path, identity: ForgeIdentity) -> Path:
    """Write the gh config that authenticates as *identity* into *directory* (0600 hosts.yml)."""
    hosts = directory / GH_HOSTS_FILE
    fd = os.open(hosts, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(gh_hosts_yml(identity))
    hosts.chmod(0o600)
    return hosts


def session_forge_env(config_dir: Path) -> dict[str, str]:
    """The environment that points gh at *config_dir* and git's credentials at gh; no secret in it.

    git reads ``GIT_CONFIG_*``: an empty ``credential.helper`` first, so a helper the account's own git
    config names cannot answer before gh does, then gh for github.com alone.
    """
    return {
        "GH_CONFIG_DIR": str(config_dir),
        "GH_TELEMETRY": "false",
        "GH_NO_UPDATE_NOTIFIER": "1",
        "GH_PROMPT_DISABLED": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "credential.helper",
        "GIT_CONFIG_VALUE_0": "",
        "GIT_CONFIG_KEY_1": f"credential.https://{GH_HOST}.helper",
        "GIT_CONFIG_VALUE_1": "!gh auth git-credential",
    }


@contextmanager
def bot_runner(
    account: str, *, env: dict[str, str], runner: rp.Runner | None = None
) -> Iterator[tuple[rp.Runner, ForgeIdentity]]:
    """A runner whose every call authenticates as *account*'s bot, through a private gh config."""
    identity = read_forge_identity(account, env=env)
    base = {k: v for k, v in env.items() if k not in AMBIENT_GH_TOKEN_VARS}
    inner = runner if runner is not None else rp._default_runner
    with tempfile.TemporaryDirectory(prefix="trailhead-gh-") as config_dir:
        write_gh_config(Path(config_dir), identity)
        run_env = {**base, "GH_CONFIG_DIR": config_dir, "GH_PROMPT_DISABLED": "1"}

        def run_as_bot(cmd: list[str], **kwargs):
            return inner(cmd, **{**kwargs, "env": run_env})

        yield run_as_bot, identity
