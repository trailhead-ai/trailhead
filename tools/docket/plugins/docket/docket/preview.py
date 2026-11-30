"""`docket preview`: where a move would land on a caller-supplied order, with nothing saved.

    docket preview -- <vault> top <REF> order <REF>...
    docket preview -- <vault> before <ANCHOR-REF> <REF> order <REF>...
    docket preview -- <vault> after <ANCHOR-REF> <REF> order <REF>...

Every value after `--` is its own argument. The `order` is the list the caller is looking at: it must hold exactly
the entries of the vault's stored list (the same set, none twice), and the move is placed from that order, not the
stored one, with the stored `depends_on` of each entry. The stored list is read without the docket lock and nothing
is written or synced; lore is asked only for the vault list and for the status of the entries some entry waits on
(a finished one holds nothing), the way `top` and `move` ask, under the same cap but a shorter time budget and per-lookup timeout (Outpost ends a preview at 5 s; a target not
answered in time counts as unfinished), a few at a time.
The placement is the one the real commands apply (`changes.place_top`, `changes.place_move`).

Result, exit 0:

    {"outcome": "previewed", "vault": V, "order": [REF...], "carried": [REF...],
     "placed_near": null | {"side": "before" | "after", "blocking": REF}}

`order` is the whole list after the move, `carried` the entries moved to keep the rule (in their new order), and
`placed_near` is set when the entry could not land where asked: `side` is the side of the anchor it landed on and
`blocking` the unfinished entry that kept it from the asked place. A `top` is never placed near. A preview order
is accepted by the real `set-order` on the same list.

Refusal, exit 2, nothing read past the refusal: `{"outcome": "refused", "reason": CODE}` with CODE one of
`order-mismatch` (the supplied order is not the stored list's entries), `unknown-entry` (the entry to move or
the anchor is not on the list, or a REF is malformed, starts with a dash or names another vault),
`same-entry`, `cycle` (the stored dependencies form one; `"cycle": [REF...]` in cycle order, from the member
the supplied order lists first) and `unconfigured-vault` (the vault is malformed or not configured). A value that
is malformed or starts with a dash is refused before lore is asked anything. A request that does not follow the
grammar is a usage error: `docket: <message>` on stderr, exit 2, no document. An unreadable stored list is the
usual `docket: <message>` on stderr, exit 1.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, NamedTuple, Sequence

from docket import changes, ranking
from docket.report import _timed_runner, ref_text
from docket.statuses import LOOKUP_CAP, Lookup, lookup
from docket.store import Runner, Store, default_runner
from docket.validate import Ref, Refused, configured_vaults, parse_ref, parse_vault

LOOKUP_WORKERS = 8
# Outpost ends a preview at 5 s: one lookup is cut at the timeout and none starts after the budget, so a slow
# target is counted unknown (unfinished) and the preview still answers.
LOOKUP_TIMEOUT_SECONDS = 2
LOOKUP_BUDGET_SECONDS = 2.0
_PLACES = ("before", "after")
_ORDER = "order"


class _Refusal(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.doc = {"outcome": "refused", "reason": reason, **extra}


class _Usage(Exception):
    pass


class _Request(NamedTuple):
    vault: str
    where: str
    anchor: Ref | None
    moved: Ref
    order: list[Ref]


def _parse(words: Sequence[str]) -> _Request:
    if len(words) < 2 or words[1] not in ("top", *_PLACES):
        raise _Usage("expected <vault> top|before|after ...")
    where = words[1]
    head = 4 if where == "top" else 5
    if len(words) <= head or words[head - 1] != _ORDER:
        raise _Usage("expected "
                     + ("<vault> top <REF> order <REF>..." if where == "top"
                        else f"<vault> {where} <ANCHOR-REF> <REF> order <REF>..."))
    try:
        vault = parse_vault(words[0])
    except Refused:
        raise _Refusal("unconfigured-vault") from None
    try:
        refs = [parse_ref(w) for w in (*words[2:head - 1], *words[head:])]
    except Refused:
        raise _Refusal("unknown-entry") from None
    if any(r.vault != vault for r in refs):
        raise _Refusal("unknown-entry")
    anchor, moved = (None, refs[0]) if where == "top" else (refs[0], refs[1])
    return _Request(vault, where, anchor, moved, refs[1 if where == "top" else 2:])


def _look_up(runner: Runner, vault: str, targets: Sequence[tuple[str, str]], clock: Callable[[], float],
             workers: int, cap: int, budget: float) -> dict[tuple[str, str], Lookup]:
    """The status of each target, a few at a time. Each lookup counts against `cap` and is made only while
    `budget` seconds are not spent; past either a target is unknown, which holds what waits on it."""
    if not targets:
        return {}
    started = clock()
    guard = threading.Lock()
    made = 0

    def one(key: tuple[str, str]) -> Lookup:
        nonlocal made
        with guard:
            if made >= cap or clock() - started >= budget:
                return Lookup(unknown=True)
            made += 1
        return lookup(runner, vault, key)

    with ThreadPoolExecutor(max_workers=min(workers, len(targets))) as pool:
        return dict(zip(targets, pool.map(one, targets)))


def _preview(req: _Request, store: Store, lookup_runner: Runner, clock: Callable[[], float],
             workers: int, cap: int, budget: float) -> dict[str, Any]:
    stored = store.read_list(req.vault)
    order = [r.key for r in req.order]
    if len(set(order)) != len(order) or set(order) != {e.key for e in stored.entries}:
        raise _Refusal("order-mismatch")
    if req.anchor is not None and req.anchor == req.moved:
        raise _Refusal("same-entry")
    if req.moved.key not in order or (req.anchor is not None and req.anchor.key not in order):
        raise _Refusal("unknown-entry")
    by_key = {e.key: e for e in stored.entries}
    entries = [by_key[k] for k in order]
    cycle = ranking.find_cycle(entries)
    if cycle is not None:
        raise _Refusal("cycle", cycle=[ref_text(req.vault, k) for k in cycle])
    waited_on = list(dict.fromkeys(d for e in entries for d in e.depends_on if d in by_key))
    looked = _look_up(lookup_runner, req.vault, waited_on, clock, workers, cap, budget)
    unfinished = {k for k in order if k not in looked or not looked[k].finished}
    near = None
    if req.anchor is None:
        placement = changes.place_top(entries, unfinished, req.moved.key)
    else:
        placement = changes.place_move(req.where, entries, unfinished, req.moved.key, req.anchor.key)
        move = argparse.Namespace(ref=req.moved, anchor=req.anchor, where=req.where)
        status, _ = changes.move_outcome(req.vault, move, entries, unfinished, placement)
        if status["status"] == "placed-near":
            landed = placement.order
            side = "before" if landed.index(req.moved.key) < landed.index(req.anchor.key) else "after"
            near = {"side": side, "blocking": status["blocking"]}
    return {"outcome": "previewed", "vault": req.vault, "order": [ref_text(req.vault, k) for k in placement.order],
            "carried": [ref_text(req.vault, k) for k in placement.carried], "placed_near": near}


def make_command(runner: Runner = default_runner, lookup_clock: Callable[[], float] = time.monotonic, *,
                 lookup_workers: int = LOOKUP_WORKERS, lookup_cap: int = LOOKUP_CAP,
                 lookup_budget: float = LOOKUP_BUDGET_SECONDS) -> Any:
    """The `preview` command, reaching lore through `runner`; the lookup limits are injectable for tests."""
    from docket.cli import Command

    lookup_runner = _timed_runner(LOOKUP_TIMEOUT_SECONDS) if runner is default_runner else runner

    def add(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("words", nargs="+", metavar="WORD",
                            help="<vault> top <REF> order <REF>... (or before|after <ANCHOR-REF> <REF> ...); after --")

    def run(args: argparse.Namespace) -> int:
        try:
            req = _parse(args.words)
            vaults = configured_vaults(runner)
            if req.vault not in vaults.names:
                raise _Refusal("unconfigured-vault")
            doc = _preview(req, Store(vaults.default_path), lookup_runner, lookup_clock,
                           lookup_workers, lookup_cap, lookup_budget)
        except _Refusal as refusal:
            doc = refusal.doc
        except _Usage as usage:
            print(f"docket: {usage}", file=sys.stderr)
            return 2
        print(json.dumps(doc, indent=2))
        return 2 if doc["outcome"] == "refused" else 0

    return Command("Preview a move on a supplied order without saving; prints a JSON result.", add, run)
