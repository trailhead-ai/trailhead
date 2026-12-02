"""Serves a previously exported file."""

import re
from pathlib import Path

EXPORTS = Path("/srv/exports").resolve()
_NAME = re.compile(r"^[a-z0-9-]+\.csv$")


def download(name: str) -> bytes:
    if not _NAME.fullmatch(name):
        raise ValueError("bad name")
    path = (EXPORTS / name).resolve()
    if EXPORTS not in path.parents:
        raise ValueError("outside the exports directory")
    return path.read_bytes()
