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

from trailhead.launch_profile import LaunchProfileError, outpost_state, validate_account, validate_broker_session
from trailhead.vcs import runner as rp

FORGE_IDENTITY_DIR = "forge-identity"
IDENTITY_FILE = "identity.json"
MERGE_IDENTITY_FILE = "merge-identity.json"
PURPOSE_BUILD = "build"
PURPOSE_MERGE = "merge"
PURPOSES = (PURPOSE_BUILD, PURPOSE_MERGE)
_PURPOSE_FILES = {PURPOSE_BUILD: IDENTITY_FILE, PURPOSE_MERGE: MERGE_IDENTITY_FILE}
GH_HOST = "github.com"
GH_HOSTS_FILE = "hosts.yml"
MAX_IDENTITY_BYTES = 16 * 1024

_LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}(\[bot\])?")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_.-]+")
AMBIENT_GH_TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")


class ForgeIdentityError(Exception):
    """The identity is absent, malformed, or cannot be stored; the message names the fix."""


class ForgeIdentityAbsent(ForgeIdentityError):
    """No identity is stored in the slot asked for."""


@dataclass(frozen=True)
class ForgeIdentity:
    """A forge login and token; construction refuses a value a gh config file could not hold safely."""

    login: str
    token: str = field(repr=False)

    def __post_init__(self) -> None:
        if not _LOGIN_RE.fullmatch(self.login):
            raise ForgeIdentityError(f"login {self.login!r} is not a forge login (letters, digits and hyphens)")
        if not _TOKEN_RE.fullmatch(self.token):
            raise ForgeIdentityError("the token has characters a forge token never holds; paste only the token")


@dataclass(frozen=True)
class MergeIdentity(ForgeIdentity):
    """The identity the hub merges as, with the operator's own forge login.

    The operator login is how merge-check tells the operator's text from everyone else's.
    """

    operator_login: str = ""

    def __post_init__(self) -> None:
        super().__post_init__()
        if not _LOGIN_RE.fullmatch(self.operator_login):
            raise ForgeIdentityError(
                f"operator login {self.operator_login!r} is not a forge login (letters, digits and hyphens)"
            )


def set_command(account: str, purpose: str = PURPOSE_BUILD) -> str:
    if purpose == PURPOSE_MERGE:
        return (
            f"ranger forge-identity set --purpose merge --account {account} "
            "--login <merger> --operator-login <you> --repo <checkout>"
        )
    return f"ranger forge-identity set --account {account} --login <bot>"


def identity_dir(account: str, *, env: dict[str, str] | None = None, platform: str | None = None) -> Path:
    validate_account(account)
    return outpost_state(env=env, platform=platform) / FORGE_IDENTITY_DIR / account


def identity_path(
    account: str,
    *,
    env: dict[str, str] | None = None,
    platform: str | None = None,
    purpose: str = PURPOSE_BUILD,
) -> Path:
    return identity_dir(account, env=env, platform=platform) / _PURPOSE_FILES[purpose]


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
    purpose: str = PURPOSE_BUILD,
    operator_login: str | None = None,
) -> Path:
    """Store *login* and *token* in *account*'s *purpose* slot, replacing any earlier identity there.

    The merge slot also stores *operator_login*; the build slot stores none.
    """
    if not _LOGIN_RE.fullmatch(login):
        raise ForgeIdentityError(f"login {login!r} is not a forge login (letters, digits and hyphens)")
    if not token.strip():
        raise ForgeIdentityError(
            f'no token on stdin; pipe it in: printf %s "$TOKEN" | '
            f"{set_command(account, purpose).replace('<bot>', login)}"
        )
    record = {"login": login, "token": token}
    if purpose == PURPOSE_MERGE:
        if not operator_login:
            raise ForgeIdentityError("a merge identity needs --operator-login, the operator's own forge login")
        MergeIdentity(login=login, token=token, operator_login=operator_login)
        record["operator_login"] = operator_login
    else:
        ForgeIdentity(login=login, token=token)
    directory = identity_dir(account, env=env, platform=platform)
    _private_dir(directory)
    name = _PURPOSE_FILES[purpose]
    final = directory / name
    tmp = directory / f".{name}.tmp"
    try:
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(record) + "\n")
        os.replace(tmp, final)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ForgeIdentityError(f"{final}: cannot write the identity: {exc.strerror or exc}") from exc
    return final


def _read_private(path: Path, account: str, purpose: str = PURPOSE_BUILD) -> str:
    """The identity file's text, read only when it is a private regular file in a private directory.

    Nothing is followed: the directory and the file are lstat'ed first, and the open refuses a
    symlink and never blocks on a FIFO.
    """
    remedy = f"run {set_command(account, purpose)} with the token on stdin, or chmod the directory 700 and the file 600"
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


def _read_slot(account: str, purpose: str, env, platform) -> dict:
    path = identity_path(account, env=env, platform=platform, purpose=purpose)
    command = set_command(account, purpose)
    try:
        text = _read_private(path, account, purpose)
    except FileNotFoundError:
        raise ForgeIdentityAbsent(
            f"no {purpose} forge identity is stored for account {account!r}; run {command} with the token on stdin"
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
        raise ForgeIdentityError(f"{path}: malformed forge identity; run {command} again with the token on stdin")
    return data


def read_forge_identity(
    account: str, *, env: dict[str, str] | None = None, platform: str | None = None
) -> ForgeIdentity:
    """The stored build identity for *account*; the plain reader the CLI and the build role share."""
    data = _read_slot(account, PURPOSE_BUILD, env, platform)
    try:
        return ForgeIdentity(login=data["login"], token=data["token"])
    except ForgeIdentityError:
        raise ForgeIdentityError(
            f"{identity_path(account, env=env, platform=platform)}: the stored identity holds a login or token "
            f"a forge would not issue; run {set_command(account)} again with the token on stdin"
        ) from None


def read_merge_identity(
    account: str, *, env: dict[str, str] | None = None, platform: str | None = None
) -> MergeIdentity:
    """The stored merge identity for *account*: its login, token and the operator's login.

    Only the hub launch and merge-check read this slot; no other role's launch does.
    """
    data = _read_slot(account, PURPOSE_MERGE, env, platform)
    operator = data.get("operator_login")
    try:
        if not isinstance(operator, str):
            raise ForgeIdentityError("no operator login")
        return MergeIdentity(login=data["login"], token=data["token"], operator_login=operator)
    except ForgeIdentityError:
        raise ForgeIdentityError(
            f"{identity_path(account, env=env, platform=platform, purpose=PURPOSE_MERGE)}: the stored merge "
            f"identity is incomplete or holds a value a forge would not issue; run "
            f"{set_command(account, PURPOSE_MERGE)} again with the token on stdin"
        ) from None


@dataclass(frozen=True)
class MergeLogins:
    """The non-secret half of a hub launch's identity: who merges, whose text is the operator's, who builds."""

    login: str
    operator_login: str
    build_login: str | None = None


def launch_identity_json(merge: MergeIdentity, build_login: str | None) -> str:
    """The launch's ``identity.json`` text: three logins and no token."""
    return json.dumps({"login": merge.login, "operator_login": merge.operator_login, "build_login": build_login}) + "\n"


def _require_launch_session_directory(config: str, env: dict[str, str]) -> None:
    """Refuse a gh config directory that is not ``<Outpost state>/sessions/<id>/forge``, or whose session "
    "directory is not private to the user."""
    forge = Path(os.path.realpath(config))
    sessions = Path(os.path.realpath(outpost_state(env=env))) / "sessions"
    try:
        if forge.name != "forge" or forge.parent.parent != sessions:
            raise ForgeIdentityError("not under the session directories")
        validate_broker_session(forge.parent.name)
        info = forge.parent.lstat()
    except (ForgeIdentityError, LaunchProfileError, OSError):
        raise ForgeIdentityError(
            f"{config} is not the forge directory of a hub launch's session directory under {sessions}; "
            f"the identity.json there is not trusted"
        ) from None
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ForgeIdentityError(
            f"{forge.parent} is not owned by you or is group or world writable; the identity.json under it is not "
            f"trusted"
        )


def read_launch_identity(env: dict[str, str]) -> MergeLogins | None:
    """The logins a hub launch placed beside its gh config, when ``GH_CONFIG_DIR`` names a directory holding them.

    None when the environment names no such directory (the caller reads the token store instead). A
    file that is there but not private or not well-formed is an error, never a fall back to the store.
    """
    config = env.get("GH_CONFIG_DIR")
    if not config:
        return None
    path = Path(config) / IDENTITY_FILE
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ForgeIdentityError(f"{path}: cannot read the launch identity: {exc.strerror or exc}") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ForgeIdentityError(f"{path} is not a regular file; the hub launch writes it")
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ForgeIdentityError(
            f"{path} has mode {stat.S_IMODE(info.st_mode):04o} or another owner, not 0600 and yours; the hub "
            f"launch writes it"
        )
    _require_launch_session_directory(config, env)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            data = json.loads(handle.read(MAX_IDENTITY_BYTES + 1).decode("utf-8", "replace"))
    except OSError as exc:
        raise ForgeIdentityError(f"{path}: cannot read the launch identity: {exc.strerror or exc}") from exc
    except json.JSONDecodeError:
        data = None
    build = data.get("build_login") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or not all(isinstance(data.get(k), str) and _LOGIN_RE.fullmatch(data[k]) for k in ("login", "operator_login"))
        or not (build is None or (isinstance(build, str) and _LOGIN_RE.fullmatch(build)))
    ):
        raise ForgeIdentityError(
            f"{path}: malformed launch identity (login, operator_login and build_login are forge logins)"
        )
    return MergeLogins(login=data["login"], operator_login=data["operator_login"], build_login=build)


@contextmanager
def launch_runner(*, env: dict[str, str], runner: rp.Runner | None = None) -> Iterator[rp.Runner]:
    """A runner whose every call lets gh use the launch's own ``GH_CONFIG_DIR``; ambient gh tokens are dropped."""
    run_env = {k: v for k, v in env.items() if k not in AMBIENT_GH_TOKEN_VARS}
    run_env["GH_PROMPT_DISABLED"] = "1"
    inner = runner if runner is not None else rp._default_runner

    def run_in_launch(cmd: list[str], **kwargs):
        return inner(cmd, **{**kwargs, "env": run_env})

    yield run_in_launch


def gh_hosts_yml(identity: ForgeIdentity) -> str:
    """The ``hosts.yml`` text that authenticates gh as *identity* on github.com."""
    return f'{GH_HOST}:\n    user: "{identity.login}"\n    oauth_token: "{identity.token}"\n    git_protocol: https\n'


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
def identity_runner(
    identity: ForgeIdentity, *, env: dict[str, str], runner: rp.Runner | None = None
) -> Iterator[rp.Runner]:
    """A runner whose every call authenticates as *identity*, through a private gh config."""
    base = {k: v for k, v in env.items() if k not in AMBIENT_GH_TOKEN_VARS}
    inner = runner if runner is not None else rp._default_runner
    with tempfile.TemporaryDirectory(prefix="trailhead-gh-") as config_dir:
        write_gh_config(Path(config_dir), identity)
        run_env = {**base, "GH_CONFIG_DIR": config_dir, "GH_PROMPT_DISABLED": "1"}

        def run_as_identity(cmd: list[str], **kwargs):
            return inner(cmd, **{**kwargs, "env": run_env})

        yield run_as_identity


@contextmanager
def bot_runner(
    account: str, *, env: dict[str, str], runner: rp.Runner | None = None
) -> Iterator[tuple[rp.Runner, ForgeIdentity]]:
    """A runner whose every call authenticates as *account*'s bot, through a private gh config."""
    identity = read_forge_identity(account, env=env)
    with identity_runner(identity, env=env, runner=runner) as run_as_bot:
        yield run_as_bot, identity
