"""A `## Waiting` entry for a pending check, built with its history, shared by the tests that read one.

The history is a waiting line followed by the line that ended it, or the waiting line alone for an entry
still waiting; a closed line is written with `waiting.closed_words`, as the save task writes it.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import waiting  # noqa: E402

WAITING_DAY = "2026-11-02"
ENDING_DAY = "2026-11-03"


def check_entry_with_history(criterion: str, ending: str | None = None) -> str:
    """One pending-check entry on `criterion`: waiting, then `ending` (passed, closed, failed or released)."""
    lines = [
        f"- **{criterion}.** pending check — task/a",
        "  - check: open the page",
        "  - how: click through",
        "  - changed behaviour: yes",
        f"  - {WAITING_DAY} waiting: words",
    ]
    if ending is not None:
        words = waiting.closed_words() if ending == "closed" else "words"
        lines.append(f"  - {ENDING_DAY} {ending}: {words}")
    return "\n".join(lines) + "\n"
