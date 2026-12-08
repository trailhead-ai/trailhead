"""The operator's free text, handed to a writer script in a file so it never reaches an argv.
This module has no CLI.

    read_text(path, flag)   the file's UTF-8 text; the path must name a regular file, not a symlink
                            or a device, anywhere on disk and with any name
    flatten(raw)            one line: whitespace collapsed, control and format characters removed
    remove(path)            deletes the file when it is a regular file inside the temp directory
                            (`$TMPDIR`, else `/tmp`); a file elsewhere is left in place, and a
                            failure changes no outcome
    flag_in(argv, flag)     the path after the last `flag` of an argv that did not parse

The file is the caller's to create and the script's to remove, on every outcome. Every failure is a
`gate_plumbing.Refusal`. What the text may say is the waiting gate's to judge when the line is
certified, not this module's.
"""

from __future__ import annotations

import os
import stat
import sys
import unicodedata
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from gate_plumbing import Refusal  # noqa: E402

_REMOVED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def read_text(path: str, flag: str) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as err:
        if os.path.islink(path):
            raise Refusal(f"{flag} is a symlink; pass the file itself", "invalid-arguments", 2) from err
        raise Refusal(f"{flag} could not be opened", "invalid-arguments", 2) from err
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refusal(f"{flag} is not a regular file", "invalid-arguments", 2)
        with os.fdopen(fd, "rb", closefd=False) as f:
            raw = f.read()
    finally:
        os.close(fd)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as err:
        raise Refusal(f"{flag} is not UTF-8 text", "invalid-arguments", 2) from err


def flatten(raw: str) -> str:
    flat = " ".join(raw.split())
    return "".join(ch for ch in flat if unicodedata.category(ch) not in _REMOVED_CATEGORIES).strip()


def flag_in(argv: list[str], flag: str) -> str | None:
    found = None
    for i, token in enumerate(argv):
        if token == flag and i + 1 < len(argv):
            found = argv[i + 1]
        elif token.startswith(f"{flag}="):
            found = token.split("=", 1)[1]
    return found


def _in_temp_dir(path: str) -> bool:
    temp = os.path.realpath(os.environ.get("TMPDIR") or "/tmp")
    parent = os.path.realpath(os.path.dirname(os.path.abspath(path)))
    return os.path.commonpath([parent, temp]) == temp


def remove(path: str | None) -> None:
    if path is None or not _in_temp_dir(path):
        return
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return
    except OSError:
        return
    try:
        os.unlink(path)
    except OSError:
        pass
