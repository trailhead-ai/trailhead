#!/usr/bin/env python3
"""The pure core of a check run: the next batch of at most four checks to ask. No CLI, no I/O.

`next_batch(rows, skipped, not_to_ask_again, awaiting_description, refused_as_changed, put_back=())` takes the
rows `checklist_gather.gather_spec` returned for one spec and the run's state, and returns a
`Batch`: up to four `BatchItem`s (a row and the operator's earlier answer, shown again when the
check was refused because it changed) and `finished`, true when no pending check is left to ask.

A check is identified by `check_key(row)`: the entry's (criterion id, bare building slice id).
The state sets hold those keys; `refused_as_changed` maps a key to the earlier answer.
Set-aside criteria are never asked. `put_back` holds the keys an undo put back to waiting. Order: put-back checks first, then checks refused as changed, then checks on
slices that changed existing behaviour, then the check list's order (set date, criterion number).
"""

from __future__ import annotations

from typing import Mapping, NamedTuple

import events
from followup_gather import _shape_ok

BATCH_SIZE = 4
PENDING_CHECK = "pending check"
OPERATOR_ONLY = "operator-only: "


class BatchItem(NamedTuple):
    row: object
    earlier_answer: str | None


class Batch(NamedTuple):
    items: tuple
    finished: bool


def safe_name(name) -> bool:
    """True when `name` (a spec, vault or run name) may enter a printed command: the run log's name shape, no
    leading dash, no `..` segment."""
    return isinstance(name, str) and events.NAME_RE.fullmatch(name) is not None and _shape_ok(name)


def check_key(row) -> tuple[str, str | None]:
    return row.entry.key


def _order(row, refused: Mapping, put_back) -> tuple:
    entry = row.entry
    return (
        check_key(row) not in put_back,
        check_key(row) not in refused,
        not entry.changed_behaviour,
        entry.set_date or "",
        int(entry.criterion_id[2:]),
    )


def next_batch(rows, skipped, not_to_ask_again, awaiting_description, refused_as_changed, put_back=()) -> Batch:
    left = [
        r for r in rows
        if r.entry.kind == PENDING_CHECK
        and check_key(r) not in skipped
        and check_key(r) not in not_to_ask_again
        and check_key(r) not in awaiting_description
    ]
    left.sort(key=lambda r: _order(r, refused_as_changed, put_back))
    items = tuple(BatchItem(r, refused_as_changed.get(check_key(r))) for r in left[:BATCH_SIZE])
    return Batch(items, not left)
