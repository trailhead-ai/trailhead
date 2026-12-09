#!/usr/bin/env python3
"""The one reader and writer of a check run's state file.

The state holds three sets of check keys (see `check_run.check_key`): the skipped checks, the
checks not to be asked again and the checks awaiting a description. It lives in `STATE_FILE`
inside the run directory.

`write_state(run_dir, state, before_rename=None)` writes the whole new state to a temp file in
the same folder, flushes and fsyncs it, calls `before_rename()` (a test seam for an interruption
between the write and the swap), then renames it over the old file. A reader therefore sees the
last complete state, never half a file. If the hook raises, the old file stays and the temp file is
removed. Any OS failure raises `StateWriteError`. run_dir's own atomic write is not reused: it takes
no hook and signals failure with the run engine's `Refusal`.

`read_state(run_dir)` never raises: it returns a `RunState`, `EMPTY_STATE` when the file is absent,
or `Unreadable(reason, detail)` with reason one of `symlink`, `not-a-file`, `io-error`, `not-json`,
`wrong-shape`. The file is never followed through a symlink.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Callable, NamedTuple

STATE_FILE = "check-run-state.json"
_FIELDS = (
    ("skipped", "skipped"),
    ("not_to_ask_again", "not_to_ask_again"),
    ("awaiting_description", "awaiting_description"),
)


class RunState(NamedTuple):
    skipped: frozenset
    not_to_ask_again: frozenset
    awaiting_description: frozenset


class Unreadable(NamedTuple):
    reason: str
    detail: str


class StateWriteError(Exception):
    pass


EMPTY_STATE = RunState(frozenset(), frozenset(), frozenset())


def _encode(keys) -> list:
    return [list(k) for k in sorted(keys, key=lambda k: (k[0], k[1] or ""))]


def _decode(raw) -> frozenset:
    if not isinstance(raw, list):
        raise ValueError("not a list")
    keys = set()
    for item in raw:
        if (
            not isinstance(item, list)
            or len(item) != 2
            or not isinstance(item[0], str)
            or not (item[1] is None or isinstance(item[1], str))
        ):
            raise ValueError("not a check key")
        keys.add((item[0], item[1]))
    return frozenset(keys)


def read_state(run_dir) -> RunState | Unreadable:
    path = Path(run_dir) / STATE_FILE
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return EMPTY_STATE
    except OSError as e:
        return Unreadable("io-error", str(e))
    if stat.S_ISLNK(st.st_mode):
        return Unreadable("symlink", f"{STATE_FILE} is a symlink")
    if not stat.S_ISREG(st.st_mode):
        return Unreadable("not-a-file", f"{STATE_FILE} is not a regular file")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        return Unreadable("io-error", str(e))
    except ValueError as e:
        return Unreadable("not-json", str(e))
    if not isinstance(doc, dict):
        return Unreadable("wrong-shape", "top level is not an object")
    try:
        return RunState(*(_decode(doc[name]) for name, _ in _FIELDS))
    except (KeyError, ValueError) as e:
        return Unreadable("wrong-shape", f"{type(e).__name__}: {e}")


def write_state(run_dir, state: RunState, before_rename: Callable[[], None] | None = None) -> Path:
    directory = Path(run_dir)
    target = directory / STATE_FILE
    doc = {name: _encode(getattr(state, attr)) for name, attr in _FIELDS}
    data = (json.dumps(doc, indent=2) + "\n").encode("utf-8")
    try:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".check-run-state-", suffix=".tmp")
    except OSError as e:
        raise StateWriteError(f"cannot write {STATE_FILE}: {e.strerror}") from e
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if before_rename is not None:
            before_rename()
        os.replace(tmp, target)
    except BaseException as e:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        if isinstance(e, OSError):
            raise StateWriteError(f"cannot write {STATE_FILE}: {e.strerror}") from e
        raise
    return target
