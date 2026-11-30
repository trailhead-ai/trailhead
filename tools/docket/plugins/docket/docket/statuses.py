"""Record statuses, looked up the one way every docket surface agrees on.

`Resolver` looks a record up with `lore record show` under a count cap and a total time budget; past
either, a ref is `unknown` without a lookup. The report resolves every listed entry through it, and any
change command that needs the status of some refs of one vault (the targets of a dependency, say) calls
`Resolver.lookup(vault, (kind, slug))` on exactly those, with the same budget and cap.

A `Lookup` is one of: found (title, status), missing (`lore record show` exits 1 with "record not found"),
or unknown (the lookup failed, timed out, printed something unreadable, or fell past the cap or budget).
`finished` is true only for a found record whose status is one of `FINISHED_STATUSES`; a missing or unknown
record is therefore unfinished, and holds whatever waits on it.
"""
from __future__ import annotations

import json
import subprocess
from typing import Any, Callable

from docket.clean import clean
from docket.store import Runner
from docket.validate import show_record

FINISHED_STATUSES = frozenset({"done", "dropped", "superseded", "complete"})
LOOKUP_BUDGET_SECONDS = 20.0
LOOKUP_CAP = 200
_NOT_FOUND = "record not found"


class Lookup:
    """The outcome of one `lore record show`: found (title, status), missing, or unknown."""

    def __init__(self, title: str | None = None, status: str | None = None, *, missing: bool = False,
                 unknown: bool = False) -> None:
        self.title, self.status, self.missing, self.unknown = title, status, missing, unknown

    @property
    def finished(self) -> bool:
        return self.status is not None and self.status.lower() in FINISHED_STATUSES


def _text(value: Any) -> str | None:
    return clean(value) if isinstance(value, str) else None


def lookup(runner: Runner, vault: str, ref: tuple[str, str]) -> Lookup:
    try:
        proc = show_record(runner, vault, *ref)
    except (OSError, subprocess.SubprocessError):
        return Lookup(unknown=True)
    if proc.returncode == 1 and _NOT_FOUND in (proc.stderr or ""):
        return Lookup(missing=True)
    if proc.returncode != 0:
        return Lookup(unknown=True)
    try:
        sidecar = json.loads(proc.stdout)["sidecar"]
        return Lookup(_text(sidecar.get("title")), _text(sidecar.get("status")))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return Lookup(unknown=True)


class Resolver:
    """Looks records up under a count cap and a total time budget; past either, a ref is unknown."""

    def __init__(self, runner: Runner, budget: float, cap: int, clock: Callable[[], float]) -> None:
        self._runner, self._budget, self._cap, self._clock = runner, budget, cap, clock
        self._started = clock()
        self._calls = 0

    def lookup(self, vault: str, ref: tuple[str, str]) -> Lookup:
        if self._calls >= self._cap or self._clock() - self._started >= self._budget:
            return Lookup(unknown=True)
        self._calls += 1
        return lookup(self._runner, vault, ref)
