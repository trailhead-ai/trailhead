"""`docket preview`: where a move would land on a caller-supplied order, with nothing saved.

    docket preview -- <vault> top <REF> order <REF>...
    docket preview -- <vault> before <ANCHOR-REF> <REF> order <REF>...
    docket preview -- <vault> after <ANCHOR-REF> <REF> order <REF>...

Every value after `--` is its own argument. The `order` is the list the caller is looking at: it must hold exactly
the entries of the vault's stored list (the same set, none twice), and the move is placed from that order, not the
stored one, with the stored `depends_on` of each entry. The stored list is read without the docket lock and nothing
is written or synced; lore is asked only for the vault list and for the status of the entries some entry waits on
(a finished one holds nothing), the way `top` and `move` ask, under the same cap but a shorter time budget and
per-lookup timeout, a few at a time.

Time: Outpost ends a preview at 5 s. The clock starts when the command starts. The vault listing is cut at 1.0 s and
the stored list is a local read. No lookup starts once 2.0 s have passed since the start, whatever the listing and the
read took, and a lookup is cut at 1.5 s, so the last answer arrives by 2.0 + 1.5 = 3.5 s after the start (a lookup
that starts just before the deadline), leaving 1.5 s of the 5 s for printing. A target not answered in time counts as
unfinished.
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
grammar, or one that gives `preview` an option it does not have, is refused with `{"outcome": "refused",
"reason": "usage"}` and exit 2: the same fixed document whatever the request said (nothing of it is echoed), and
`docket: <message>` on stderr for a person. An unreadable stored list is the
usual `docket: <message>` on stderr, exit 1.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, NamedTuple, NoReturn, Sequence

from docket import changes, ranking
from docket.errors import DocketError
from docket.report import _timed_runner, ref_text
from docket.statuses import LOOKUP_CAP, Lookup, lookup
from docket.store import Runner, Store, default_runner
from docket.validate import Ref, Refused, configured_vaults, parse_ref, parse_vault

LOOKUP_WORKERS = 8
# The arithmetic is in the module docstring: budget + per-lookup timeout = 3.5 s from the start, under Outpost's 5 s.
VAULT_TIMEOUT_SECONDS = 1.0
LOOKUP_TIMEOUT_SECONDS = 1.5
LOOKUP_BUDGET_SECONDS = 2.0
_PLACES = ("before", "after")
_ORDER = "order"


class _Refusal(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.doc = {"outcome": "refused", "reason": reason, **extra}


class _Usage(_Refusal):
    def __init__(self, message: str) -> None:
        super().__init__("usage")
        self.message = message


def _print_usage(message: str) -> int:
    print(f"docket: {message}", file=sys.stderr)
    print(json.dumps(_Usage(message).doc, indent=2))
    return 2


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
             workers: int, cap: int, budget: float, started: float) -> dict[tuple[str, str], Lookup]:
    """The status of each target, a few at a time. Each lookup counts against `cap` and is made only while
    `budget` seconds since `started` are not spent; past either a target is unknown, which holds what waits on it."""
    if not targets:
        return {}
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
             workers: int, cap: int, budget: float, started: float) -> dict[str, Any]:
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
    looked = _look_up(lookup_runner, req.vault, waited_on, clock, workers, cap, budget, started)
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
    vault_runner = _timed_runner(VAULT_TIMEOUT_SECONDS) if runner is default_runner else runner

    def add(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("words", nargs="*", metavar="WORD",
                            help="<vault> top <REF> order <REF>... (or before|after <ANCHOR-REF> <REF> ...); after --")

        def usage_error(message: str) -> NoReturn:
            raise SystemExit(_print_usage(message))

        parser.error = usage_error  # type: ignore[method-assign]
        parse_known = parser.parse_known_args

        def parse_strict(args: Any = None, namespace: Any = None) -> Any:
            parsed, extras = parse_known(args, namespace)
            if extras:
                parser.error(f"unrecognized arguments: {' '.join(extras)}")
            return parsed, extras

        parser.parse_known_args = parse_strict  # type: ignore[method-assign]

    def run(args: argparse.Namespace) -> int:
        started = lookup_clock()
        try:
            req = _parse(args.words)
            try:
                vaults = configured_vaults(vault_runner)
            except subprocess.TimeoutExpired:
                raise DocketError(
                    f"cannot list vaults: lore did not answer within {VAULT_TIMEOUT_SECONDS:g} s"
                ) from None
            except OSError as exc:
                raise DocketError(f"cannot list vaults: {exc}") from None
            if req.vault not in vaults.names:
                raise _Refusal("unconfigured-vault")
            doc = _preview(req, Store(vaults.default_path), lookup_runner, lookup_clock,
                           lookup_workers, lookup_cap, lookup_budget, started)
        except _Usage as usage:
            return _print_usage(usage.message)
        except _Refusal as refusal:
            doc = refusal.doc
        print(json.dumps(doc, indent=2))
        return 2 if doc["outcome"] == "refused" else 0

    return Command("Preview a move on a supplied order without saving; prints a JSON result.", add, run)
