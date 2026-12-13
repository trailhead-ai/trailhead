#!/usr/bin/env python3
"""Gauntlet write ledger: the run directory's record of the spec writes the run has begun and finished.

    Ledger(run_root)
    ledger.intent(write, base, body)         before a write: the revision it was built over and the body to write
    ledger.landed(write, revision, body)     after it: the revision the write produced
    ledger.decide(write, body, revision)     what a (re-)run must do, from the spec as it reads now

A resumable step that writes the spec cannot tell a write that landed from one that did not by asking lore for the
spec alone: a landed write moved the revision, so the caller's own base now reads as changed by someone else. The
ledger is the run's own memory of what it meant to write. It is `write-ledger.jsonl` in the run directory, one JSON
object per line, appended and synced: an intent line {event, write, base, hash} before the write and a landed line
{event, write, revision, hash} after it. `write` names the write (a run holds several: the confirmed direction edits,
later the accepted summary), `base` the spec revision the body was built over and `hash` the SHA-256 of the body. A last
line cut short by a crash is not a line and is skipped.

`decide` reads only the latest intent of the write and believes nothing the ledger says about an outcome. The spec
decides, through the body and revision it reads now:

    LANDED  the spec body is exactly the intended one: the write landed, whether or not its landing was recorded (a
            crash between the write and the record) or a lost reply made it look failed. A landing the ledger claims
            is never believed on its own: a spec that does not show the intended body has not had the write.
    FRESH   no intent, or the revision is still the intent's base: nothing landed, so the write is made (and a new
            intent recorded).
    STALE   an intent, a body that is not the intended one and a revision other than the base: someone else changed
            the spec after the intent was recorded. Nothing is written.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

FILE = "write-ledger.jsonl"
LANDED, FRESH, STALE = "landed", "fresh", "stale"


def digest(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class Ledger:
    def __init__(self, run_root):
        self.path = Path(run_root) / FILE

    def _append(self, line: dict) -> None:
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(line, sort_keys=True) + "\n").encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)

    def _lines(self) -> list[dict]:
        if not self.path.is_file():
            return []
        found = []
        for text in self.path.read_text(encoding="utf-8").split("\n"):
            try:
                found.append(json.loads(text))
            except ValueError:
                continue
        return found

    def intent(self, write: str, base: str, body: str) -> None:
        self._append({"event": "intent", "write": write, "base": base, "hash": digest(body)})

    def landed(self, write: str, revision: str, body: str) -> None:
        self._append({"event": "landed", "write": write, "revision": revision, "hash": digest(body)})

    def is_recorded_landed(self, write: str, body: str) -> bool:
        return any(line.get("event") == "landed" and line.get("write") == write and line.get("hash") == digest(body)
                   for line in self._lines())

    def has_landed(self, write: str) -> bool:
        """Whether the ledger holds a landing for `write`, whatever body it was for."""
        return any(line.get("event") == "landed" and line.get("write") == write for line in self._lines())

    def produced(self, body: str, revision: str) -> bool:
        """Whether the spec as it reads now is one this run's writes made: a revision a landing recorded, or a body an
        intent meant to write (a landing whose record a crash lost)."""
        lines = self._lines()
        return any((line.get("event") == "landed" and line.get("revision") == revision)
                   or (line.get("event") == "intent" and line.get("hash") == digest(body)) for line in lines)

    def decide(self, write: str, body: str, revision: str) -> str:
        intents = [line for line in self._lines() if line.get("event") == "intent" and line.get("write") == write]
        if not intents:
            return FRESH
        intent = intents[-1]
        if digest(body) == intent.get("hash"):
            return LANDED
        if revision == intent.get("base"):
            return FRESH
        return STALE
