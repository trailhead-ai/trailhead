"""Private directories and atomic file writes for the eval runner's state.

``ensure_private_dir(path, label)`` creates a directory only its owner can write, and refuses one that is a
symlink, owned by another user, or writable by group or world. ``atomic_write(path, text)`` replaces a file
through a temporary sibling, so a reader never sees a partial file.
"""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path


def ensure_private_dir(path: Path, label: str) -> Path:
    """Create ``path`` (mode 0700, parents as needed) and return it; raise ``ValueError``
    naming ``label`` when it is not a real directory, is owned by another user, or is
    group- or world-writable."""
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = os.lstat(path)
    except OSError as e:
        raise ValueError(f"{label} {path} unusable: {e}") from e
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"{label} {path} is a symlink or not a directory")
    if st.st_uid != os.geteuid():
        raise ValueError(f"{label} {path} is owned by another user")
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ValueError(f"{label} {path} is group- or world-writable")
    return path


def atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
