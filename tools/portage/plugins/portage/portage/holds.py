"""Merge holds — the structural never-merge guard.

A hold names one `(repo, branch)`. `portage merge` refuses any pair whose PR
head branch is that branch while the hold exists (`cli/pr.py`), before any merge
call and whatever `[release].auto_merge` or `--operator-directed` say. Only an
operator or the orchestrator runs `portage release`; the unattended PR step never
does.

Scope: a hold is local. It is keyed by the repo's real path and the branch name on this
machine's portage state directory, so it binds only a `portage merge` run that reads that
same state directory against that same checkout path. It does not stop a merge made by hand,
through the host's own interface, by a run with a different state directory, or against the
same repository cloned at another path.

State lives under `<portage state dir>/holds/`, resolved through
`trailhead.paths.state_dir` and never built by hand. One file per hold, named by
the digest of the repo's real path then the digest of the branch, so no caller-supplied string
becomes a path segment. Holding is idempotent: the same pair always names the
same file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from trailhead import paths

BRANCH_PATTERN = re.compile(r"[A-Za-z0-9._/-]+")


class HoldError(ValueError):
    """A hold/release request that is refused (invalid branch name)."""


def validate_branch(branch: str) -> None:
    if not BRANCH_PATTERN.fullmatch(branch):
        raise HoldError(f"invalid branch name {branch!r}: must match ^[A-Za-z0-9._/-]+$")


def validate_repo(repo: str) -> None:
    if not os.path.isabs(repo) or not os.path.isdir(repo):
        raise HoldError(
            f"invalid repo {repo!r}: must be an absolute path to an existing directory "
            "(the repo path of a `portage merge` pair)"
        )


def _repo_key(repo: str) -> str:
    return os.path.realpath(repo)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _holds_dir() -> Path:
    return paths.state_dir("portage") / "holds"


def _hold_file(repo: str, branch: str) -> Path:
    return _holds_dir() / f"{_digest(_repo_key(repo))}-{_digest(branch)}.json"


def hold(repo: str, branch: str) -> None:
    validate_repo(repo)
    validate_branch(branch)
    f = _hold_file(repo, branch)
    paths.ensure_dir(f.parent)
    tmp = f.with_name(f.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"repo": _repo_key(repo), "branch": branch}), encoding="utf-8")
    os.replace(tmp, f)


def release(repo: str, branch: str) -> None:
    """Clear the hold; releasing a branch that is not held is not an error."""
    validate_repo(repo)
    validate_branch(branch)
    _hold_file(repo, branch).unlink(missing_ok=True)


def is_held(repo: str, branch: str) -> bool:
    """Whether the pair is held. Fails closed: an entry of any kind (a symlink included, never
    followed) counts as held, and so does one that cannot be examined."""
    try:
        _hold_file(repo, branch).lstat()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return True


MAX_ENTRY_BYTES = 64 * 1024


def _read_regular(path: Path) -> str:
    """The text of a regular-file hold entry; OSError for anything else, so the caller fails closed.

    The entry is examined with lstat before it is opened, so a FIFO, a device, a directory or a
    symlink is never opened; the open itself refuses a symlink swapped in meanwhile and never
    blocks. The read is bounded: an entry over MAX_ENTRY_BYTES is refused.
    """
    if not stat.S_ISREG(path.lstat().st_mode):
        raise OSError(f"{path} is not a regular file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(MAX_ENTRY_BYTES + 1)
    if len(data) > MAX_ENTRY_BYTES:
        raise OSError(f"{path} is larger than {MAX_ENTRY_BYTES} bytes")
    return data.decode("utf-8")


def has_any_hold(repo: str) -> bool:
    """Whether any branch of `repo` is held. Fails closed: a holds directory that
    exists but cannot be listed, an entry named for the repo whatever it contains, and an
    entry that is not a regular file, is oversized, cannot be read or is not a JSON object
    all count as held."""
    key = _repo_key(repo)
    prefix = f"{_digest(key)}-"
    try:
        with os.scandir(_holds_dir()) as it:
            entries = [Path(e.path) for e in it if e.name.endswith(".json")]
    except FileNotFoundError:
        return False
    except OSError:
        return True
    for f in entries:
        if f.name.startswith(prefix):
            return True
        try:
            entry = json.loads(_read_regular(f))
        except (OSError, ValueError):
            return True
        if not isinstance(entry, dict) or entry.get("repo") == key:
            return True
    return False
