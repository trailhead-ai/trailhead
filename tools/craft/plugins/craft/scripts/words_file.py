"""The operator's free text, handed to a writer script in a file so it never reaches an argv.
This module has no CLI.

    read_text(path, flag)   the file's UTF-8 text; the file must be one `mktemp` could have made
                            (a regular file, not a symlink, owned by this user, named `tmp.` plus 6 or
                            more letters or digits, directly in `$TMPDIR`, else `/tmp`)
    flatten(raw)            one line: whitespace collapsed, control and format characters removed
    check_words(words)      refuses words over `MAX_WORDS_CHARS` (`words-too-long`) or credential-shaped
                            (`credential-shaped-words`; a tripwire, not a guarantee)
    remove(path)            deletes the file when it is one `mktemp` made; a failure changes no outcome
    flag_in(argv, flag)     the path after the last `flag` of an argv that did not parse

The file is the caller's to create and the script's to remove, on every outcome. Every failure is a
`gate_plumbing.Refusal`.
"""

from __future__ import annotations

import os
import re
import stat
import sys
import unicodedata
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from criterion_gate import _scrub_credential_shaped  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402

MAX_WORDS_CHARS = 500
_MAX_FILE_BYTES = 64 * 1024
_MKTEMP_NAME = re.compile(r"tmp\.[A-Za-z0-9]{6,}")
_REMOVED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def _is_mktemp_file(st: os.stat_result, uid: int) -> bool:
    return stat.S_ISREG(st.st_mode) and st.st_uid == uid


def mktemp_made(path: str, uid: int | None = None) -> bool:
    """Whether `path` is a plain file `mktemp` could have made for this user: a regular file (not a
    symlink) owned by the current uid, named `tmp.` plus 6 or more letters or digits, directly in
    `$TMPDIR` (else `/tmp`). `uid` is the owner required, this process's effective uid by default."""
    uid = os.geteuid() if uid is None else uid
    directory = os.environ.get("TMPDIR") or "/tmp"
    parent, name = os.path.split(path)
    if not _MKTEMP_NAME.fullmatch(name) or os.path.realpath(parent) != os.path.realpath(directory):
        return False
    try:
        return _is_mktemp_file(os.lstat(path), uid)
    except OSError:
        return False


def read_text(path: str, flag: str, uid: int | None = None) -> str:
    uid = os.geteuid() if uid is None else uid
    if not mktemp_made(path, uid):
        raise Refusal(f"{flag} must be the file mktemp made", "invalid-arguments", 2)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as f:
            if not _is_mktemp_file(os.fstat(f.fileno()), uid):
                raise OSError("not a regular file")
            raw = f.read(_MAX_FILE_BYTES + 1)
        if len(raw) > _MAX_FILE_BYTES:
            raise Refusal("the words are too long", "words-too-long", 1)
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refusal(f"{flag} could not be read as UTF-8 text", "invalid-arguments", 2)


def flatten(raw: str) -> str:
    flat = " ".join(raw.split())
    return "".join(ch for ch in flat if unicodedata.category(ch) not in _REMOVED_CATEGORIES).strip()


def check_words(words: str) -> None:
    if len(words) > MAX_WORDS_CHARS:
        raise Refusal(f"the words are longer than {MAX_WORDS_CHARS} characters", "words-too-long", 1)
    if _scrub_credential_shaped(words) != words:
        raise Refusal("the words look like a credential", "credential-shaped-words", 1)


def flag_in(argv: list[str], flag: str) -> str | None:
    found = None
    for i, token in enumerate(argv):
        if token == flag and i + 1 < len(argv):
            found = argv[i + 1]
        elif token.startswith(f"{flag}="):
            found = token.split("=", 1)[1]
    return found


def remove(path: str | None, uid: int | None = None) -> None:
    if path is None or not mktemp_made(path, uid):
        return
    try:
        os.unlink(path)
    except OSError:
        pass
