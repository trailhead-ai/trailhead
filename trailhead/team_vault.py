"""Clone a team's private lore vault with a read-only deploy key and register it with lore.

Driven by ``trailhead install --vault-repo OWNER/REPO --vault-key-secret NAME``, for a machine
that is set up by a script nobody is watching, such as a cloud agent's sandbox. NAME is the
environment variable holding the private key; the key itself is never an argument.

Key handling (binding):
  - ``take_key`` removes the variable from the environment it is given, so nothing the install
    starts afterwards inherits the key.
  - The key is on disk only inside ``_key_dir``, a 0700 temporary directory that is removed on
    success, on failure, and on SIGTERM, SIGHUP, SIGQUIT and SIGINT. A process that ends any other
    way during the check or the clone, such as by SIGKILL, leaves it behind. Nothing written to the clone names it.
  - No message contains the key, or a rejected option's value (someone may paste the key there by
    mistake).

The clone goes to ``ssh.github.com:443``, GitHub's SSH endpoint on the HTTPS port: it works where
port 22 is closed, and where github.com addresses are rewritten to a proxy that cannot reach the
vault. GitHub's host key is pinned below, and the machine's own git and ssh configuration is not read for
the clone, so a rewrite rule or an extra trusted host there cannot put another vault in its place.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
from collections.abc import Iterator, MutableMapping
from pathlib import Path

from trailhead.paths import ensure_dir, state_dir

_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9._-]*")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PEM = re.compile(r"-----BEGIN ([A-Z ]*PRIVATE KEY)-----(.*)-----END \1-----", re.DOTALL)
_BASE64 = re.compile(r"[A-Za-z0-9+/]+={0,3}")

#: Published at https://api.github.com/meta (``ssh_keys``).
_GITHUB_HOST_KEY = (
    "[ssh.github.com]:443 ssh-ed25519 "
    "AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n"
)


class TeamVaultError(Exception):
    """The team vault could not be set up. The message never contains key material."""


def check_options(repo: str | None, secret: str | None) -> bool:
    """True when a team vault was asked for, False when neither option was given."""
    if not repo and not secret:
        return False
    if not repo or not secret:
        raise TeamVaultError("--vault-repo and --vault-key-secret go together; only one was given")
    if not _REPO.fullmatch(repo):
        raise TeamVaultError("--vault-repo must be a GitHub repository, written OWNER/REPO")
    if not _VARIABLE.fullmatch(secret):
        raise TeamVaultError("--vault-key-secret takes the name of the secret that holds the key, not the key itself")
    return True


def rebuild_key(text: str) -> str | None:
    """*text* as a well-formed PEM private key, or None when part of it is missing.

    Saving a key as a variable can drop its line breaks, or turn them into spaces or a literal
    ``\\n``. Only the two marker lines and the base64 between them are used.
    """
    found = _PEM.search(text.replace("\\r", "").replace("\\n", "\n"))
    if found is None:
        return None
    label, body = found.group(1), "".join(found.group(2).split())
    if not _BASE64.fullmatch(body):
        return None
    lines = [body[i : i + 70] for i in range(0, len(body), 70)]
    return "\n".join([f"-----BEGIN {label}-----", *lines, f"-----END {label}-----", ""])


def take_key(secret: str, env: MutableMapping[str, str]) -> str:
    """Remove the variable *secret* from *env* and return the whole private key it held.

    Raises ``TeamVaultError`` when it is unset, or is not a complete key that ``ssh-keygen`` can read.
    """
    raw = env.pop(secret, "")
    if not raw.strip():
        # Not named: a variable that does not exist may be a piece of the key, pasted by mistake.
        raise TeamVaultError("the variable named by --vault-key-secret is not set, so there is no key for the vault")
    key = rebuild_key(raw)
    if key is not None:
        with _key_dir(key, env) as folder:
            try:
                check = subprocess.run(
                    ["ssh-keygen", "-y", "-P", "", "-f", str(folder / "key")],
                    env=dict(env),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                )
            except OSError as exc:
                raise TeamVaultError(
                    f"could not run ssh-keygen to check the vault's key ({type(exc).__name__})"
                ) from exc
        if check.returncode == 0:
            return key
    raise TeamVaultError(
        f"{secret} is not a complete private key: part of it is missing or damaged, or it has a passphrase. "
        "Save the whole key file, from its BEGIN line to its END line"
    )


@contextlib.contextmanager
def _key_dir(key: str, env: MutableMapping[str, str]) -> Iterator[Path]:
    """A private directory holding ``key`` and ``known_hosts``, removed however the block ends."""

    def stop(signum, _frame):
        raise SystemExit(128 + signum)

    previous = {}
    if threading.current_thread() is threading.main_thread():
        previous = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)}
    try:
        with tempfile.TemporaryDirectory(prefix="trailhead-vault-", dir=env.get("TMPDIR") or None) as name:
            folder = Path(name)
            fd = os.open(folder / "key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(key)
            (folder / "known_hosts").write_text(_GITHUB_HOST_KEY)
            yield folder
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def vault_name(repo: str) -> str:
    """The lore name for *repo*: its own name in lower case, without ``.git`` or a ``-vault`` ending."""
    return repo.split("/")[1].lower().removesuffix(".git").removesuffix("-vault")


def install_team_vault(repo: str, key: str, *, env: dict[str, str], lore_bin: Path, file=None) -> None:
    """Clone *repo* into lore's vaults folder and register it, so agents can search and write it.

    Run this before ``lore init``: on a machine with no default vault yet, the team's vault becomes
    the default, which is where ``lore record create`` saves when no vault is named. Where a default
    already exists it is left alone and the vault is added with team scope.

    A vault already registered under this name is left as it is, since it may hold records that
    exist nowhere else.
    """
    name = vault_name(repo)

    def lore(*args: str) -> str:
        try:
            done = subprocess.run([str(lore_bin), *args], env=env, capture_output=True, text=True)
        except OSError as exc:
            raise TeamVaultError(f"could not run lore ({type(exc).__name__})") from exc
        if done.returncode != 0:
            raise TeamVaultError(f"`lore {args[0]} {args[1]}` failed: {done.stderr.strip()}")
        return done.stdout

    vaults = json.loads(lore("vault", "ls", "--json"))
    if any(v["name"] == name for v in vaults):
        print(f"trailhead: vault {name!r} is already registered; left as it is", file=file)
        return

    dest = state_dir("lore", env=env) / "vaults" / name
    if dest.exists():
        raise TeamVaultError(f"{dest} already exists but is not registered with lore; move it away and run this again")
    ensure_dir(dest.parent)
    _clone(repo, key, dest, env)
    scope = "team" if any(v["scope"] == "default" for v in vaults) else "default"
    lore("vault", "add", name, "--scope", scope, "--path", str(dest))
    print(f"trailhead: vault {name!r} cloned from {repo} to {dest} ({scope} scope)", file=file)


def _clone(repo: str, key: str, dest: Path, env: dict[str, str]) -> None:
    """A shallow clone of *repo* at *dest*, without the vault's ``sites/``, or nothing at all."""
    staging = Path(tempfile.mkdtemp(prefix=f".{dest.name}-", dir=dest.parent))
    url = f"ssh://git@ssh.github.com:443/{repo.removesuffix('.git')}.git"
    try:
        with _key_dir(key, env) as folder:
            options = (
                "IdentitiesOnly=yes",
                "IdentityAgent=none",
                "BatchMode=yes",
                "ConnectTimeout=30",
                "ServerAliveInterval=15",
                "ServerAliveCountMax=4",
                "StrictHostKeyChecking=yes",
                "GlobalKnownHostsFile=/dev/null",
                f"UserKnownHostsFile={folder / 'known_hosts'}",
            )
            ssh = shlex.join(
                ["ssh", "-F", "/dev/null", "-i", str(folder / "key"), *(arg for o in options for arg in ("-o", o))]
            )
            git_env = {
                **env,
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_COUNT": "0",
                "GIT_SSH_COMMAND": ssh,
                "GIT_TERMINAL_PROMPT": "0",
            }
            for args in (
                ["clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout", url, str(staging)],
                ["-C", str(staging), "sparse-checkout", "set", "--no-cone", "/*", "!/sites/"],
                ["-C", str(staging), "checkout", "-q"],
            ):
                done = subprocess.run(
                    ["git", *args], env=git_env, stdin=subprocess.DEVNULL, capture_output=True, text=True
                )
                if done.returncode != 0:
                    raise TeamVaultError(f"could not clone the vault {repo}: {done.stderr.strip()}")
        os.rename(staging, dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
