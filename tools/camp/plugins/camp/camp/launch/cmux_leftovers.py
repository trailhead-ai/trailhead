"""The terminals a stop of a workspace's cmux session has still to end.

Closing a cmux row leaves its terminals running, and once the row is gone
nothing in cmux ties them to the workspace. So before `camp stop` closes the
row it writes the ids of the terminals it is about to end here, beside the
workspace's manifest, and drops the record only when cmux confirms every one
has ended. A stop that could not end some of them, or that was interrupted,
is finished by running it again.

A record that cannot be read is an error, never "nothing left to end".
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Sequence

LEFTOVERS_FILENAME = "cmux-terminals-to-end.json"

#: Ids go back to cmux as a command word, where `current` or an option would
#: name something else: only a full terminal id is accepted from the file.
_TERMINAL_ID_RE = re.compile(r"term_[0-9A-Za-z_]+")


def leftovers_path(ws_dir: Path) -> Path:
    return Path(ws_dir) / LEFTOVERS_FILENAME


def read_leftovers(ws_dir: Path) -> tuple[list[str] | None, str | None]:
    """The recorded terminal ids (empty with no record), or ``(None, why)``."""
    path = leftovers_path(ws_dir)
    try:
        # Only a regular file is opened: reading a pipe would wait forever.
        if not stat.S_ISREG(path.stat().st_mode):
            raise OSError("it is not a regular file")
        ids = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError, RecursionError) as exc:
        return None, f"camp cannot read {path}, the terminals an earlier stop left running: {exc}"
    if not isinstance(ids, list) or not all(isinstance(i, str) and _TERMINAL_ID_RE.fullmatch(i) for i in ids):
        return None, f"{path}, the terminals an earlier stop left running, does not hold a list of terminal ids"
    return ids, None


def write_leftovers(ws_dir: Path, terminals: Sequence[str]) -> str | None:
    """Record *terminals* in place of what was recorded, or drop the record
    when there are none. Returns ``None``, or why it could not; the previous
    record is then intact."""
    path = leftovers_path(ws_dir)
    try:
        if not terminals:
            path.unlink(missing_ok=True)
            return None
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cmux-terminals-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(list(terminals), f)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError as exc:
        return f"camp cannot write {path}, where it keeps the terminals it has still to end: {exc}"
    return None
