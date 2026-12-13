"""The `--same-meaning` answers a spec amend owes for every criterion it rewords.

A fixture that rewords a ready spec's criteria through the real `lore record amend` names each reworded
criterion as meaning the same thing, unless it already reopens it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from covers_gate import parse_criteria_with_text  # noqa: E402

_MARKER = re.compile(r"^\s*(?:-\s*)?\*\*(AC\d+)\.\*\*")
_PUNCTUATION = re.compile(r"[^\w\s]")


def _wording(text: str) -> str:
    text = _MARKER.sub("", text, count=1)
    return " ".join(_PUNCTUATION.sub("", text).casefold().split())


def _words(body: str) -> dict[str, str]:
    return {i: _wording(t) for i, t in parse_criteria_with_text(body) if i is not None}


def reworded(old_body: str, new_body: str) -> list[str]:
    """Ids declared in both bodies whose normalized words differ."""
    old, new = _words(old_body), _words(new_body)
    return sorted((i for i in old.keys() & new.keys() if old[i] != new[i]), key=lambda i: int(i[2:]))


def same_meaning_flags(old_body: str, new_body: str, reopen=()) -> list[str]:
    """`--same-meaning ACn` for every criterion the amend rewords and does not reopen."""
    out: list[str] = []
    for ident in reworded(old_body, new_body):
        if ident not in reopen:
            out += ["--same-meaning", ident]
    return out
