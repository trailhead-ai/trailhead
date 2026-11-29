"""The docket ordering rule: one pure module, no I/O, that every change command and the report share.

Vocabulary. Refs are the store's `(kind, slug)` pairs. `entries` is a list's entries in order; only each
entry's `key` and `depends_on` are read. `unfinished` is the set of refs whose record is not finished (a
record that does not resolve, or whose status could not be read, belongs in it: it still holds what waits
on it). This module has no status vocabulary of its own; callers decide which refs are unfinished.

An entry *waits on* another when a chain of stored dependencies leads from the first to the second, through
entries of any status, along entries that are in the list. A ref to an entry that is not in the list is
ignored everywhere. The rule: every entry sits below every unfinished entry it waits on.

Contracts.
- `closures`: every entry's closure just described, never including the entry itself, built once per call.
- `find_cycle`: the first cycle found, as the ordered refs [a, b, c] meaning a waits on b waits on c waits
  on a, rotated to begin at the member listed first; None when there is none.
- `out_of_order`: each (entry, waited-on) pair where the entry sits above an unfinished entry it waits on.
- Placements (`place_before`, `place_after`) and `settle` return a `Placement`: the new order, the entries
  carried (other than the asked one), and, for a move, `landed` when it went to the other side of its anchor than
  asked. A carried entry is one a placement raised above, or sank below, entries it was not before; an entry
  merely displaced by that is not carried.
    * place_before: directly before the anchor, then what the moved entry waits on and what the anchor waits on
      (unfinished, below the anchor) rise to just above the moved entry, and
      the entries that wait on it and sit above it sink to just below the anchor. When the anchor is an
      unfinished entry it waits on, it goes directly after the anchor instead (what else it waits on rises
      above the anchor, what waits on the anchor stays between), `landed` "after" when it got there.
    * place_after: directly after the anchor, with what it waits on that sits below the anchor and does not
      wait on it raised to just above the anchor, and the entries that wait on it and sit above it sunk to just
      below it. When the moved entry is unfinished and the anchor waits on it, it goes directly before the
      anchor instead (the entries that wait on it sink below the anchor), `landed` "before" when it got there.
    * settle: repairs every remaining entry above something it waits on by raising what it waits on, in list
      order; the asked entry keeps its place, so an entry above it that waits on it sinks instead of the
      asked entry rising. Where a carried set is itself out of order, a stable topological order keyed on
      current position decides it. With `read`, carried is judged against the list as read.
  When settling raises the anchor (or what the moved entry waits on) away from the moved entry, the moved
  entry goes with it and lands directly beside the anchor wherever the rule allows that, so a move is only
  placed-near when entries really have to sit between: `must_sit_between` names them.
  Entries not linked to the moved entry by a chain keep their relative order when the list was right to begin
  with. A finished entry holds nothing; an unknown or missing one does.
- A list whose dependencies form a cycle refuses every placement and `settle` with `CycleError` before any
  ordering is attempted; no cycle means every operation terminates.
"""
from __future__ import annotations

import dataclasses
import heapq
from dataclasses import dataclass
from typing import AbstractSet, Mapping, Sequence

from docket.errors import DocketError
from docket.store import Entry

Ref = tuple[str, str]


class RankingError(DocketError):
    """Any refusal by the ordering rule."""


class CycleError(RankingError):
    """The dependencies form a cycle; `cycle` is its ordered refs."""

    def __init__(self, cycle: Sequence[Ref]):
        self.cycle = list(cycle)
        path = " -> ".join(_name(r) for r in [*self.cycle, self.cycle[0]])
        super().__init__(
            f"dependencies form a cycle ({path}); remove one of them with `docket undepend` to break it"
        )


class UnknownEntryError(RankingError):
    """A moved or anchor entry that is not in the list."""


@dataclass(frozen=True)
class Placement:
    """order: the whole new order. carried: entries other than the asked one that were moved, in new order.
    landed: "after" or "before" when a move landed directly on that side of its anchor, the side the dependencies
    left it rather than the side asked; None otherwise."""

    order: tuple[Ref, ...]
    carried: tuple[Ref, ...] = ()
    landed: str | None = None


def _name(ref: Ref) -> str:
    return f"{ref[0]}/{ref[1]}"


def _graph(entries: Sequence[Entry]) -> dict[Ref, tuple[Ref, ...]]:
    keys = {e.key for e in entries}
    return {e.key: tuple(d for d in e.depends_on if d in keys) for e in entries}


def _closures(graph: Mapping[Ref, tuple[Ref, ...]]) -> dict[Ref, frozenset[Ref]]:
    out: dict[Ref, frozenset[Ref]] = {}
    for start in graph:
        seen: set[Ref] = set()
        stack = list(graph[start])
        while stack:
            node = stack.pop()
            if node not in seen:
                seen.add(node)
                stack.extend(graph[node])
        seen.discard(start)
        out[start] = frozenset(seen)
    return out


def closures(entries: Sequence[Entry]) -> dict[Ref, frozenset[Ref]]:
    """Every entry in the list mapped to every entry it waits on through any chain of stored dependencies,
    whatever the status of the entries in between. Refs to entries not in the list are ignored; an entry is
    never in its own set. Built in one pass over the list: a caller that needs several entries' sets builds
    this once and looks each up."""
    return _closures(_graph(entries))


def find_cycle(entries: Sequence[Entry]) -> list[Ref] | None:
    """The first cycle among the stored dependencies as ordered refs (each waits on the next, the last on the
    first), beginning at the member listed first; None when the dependencies are acyclic."""
    graph = _graph(entries)
    index = {e.key: i for i, e in enumerate(entries)}
    state: dict[Ref, int] = {}
    for root in graph:
        if root in state:
            continue
        path: list[Ref] = [root]
        state[root] = 1
        frames = [iter(graph[root])]
        while frames:
            nxt = next(frames[-1], None)
            if nxt is None:
                state[path.pop()] = 2
                frames.pop()
            elif state.get(nxt) == 1:
                cycle = path[path.index(nxt):]
                first = min(range(len(cycle)), key=lambda i: index[cycle[i]])
                return cycle[first:] + cycle[:first]
            elif nxt not in state:
                state[nxt] = 1
                path.append(nxt)
                frames.append(iter(graph[nxt]))
    return None


def _refuse_cycle(entries: Sequence[Entry]) -> None:
    cycle = find_cycle(entries)
    if cycle is not None:
        raise CycleError(cycle)


def out_of_order(entries: Sequence[Entry], unfinished: AbstractSet[Ref],
                 closed: Mapping[Ref, frozenset[Ref]] | None = None) -> list[tuple[Ref, Ref]]:
    """Each (entry, waited-on) where the entry sits above an unfinished entry it waits on, in list order of
    the entry and then of the waited-on. `closed` is `closures(entries)` when the caller already holds it."""
    if closed is None:
        closed = closures(entries)
    pos = {e.key: i for i, e in enumerate(entries)}
    found = []
    for e in entries:
        late = [w for w in closed[e.key] if w in unfinished and pos[w] > pos[e.key]]
        found.extend((e.key, w) for w in sorted(late, key=pos.__getitem__))
    return found


def _require(entries: Sequence[Entry], *refs: Ref) -> None:
    keys = {e.key for e in entries}
    for ref in refs:
        if ref not in keys:
            raise UnknownEntryError(f"{_name(ref)} is not in the list")


def _settle(
    entries: Sequence[Entry],
    working: list[Ref],
    unfinished: AbstractSet[Ref],
    fixed: Ref | None,
    sink_below: Ref | None = None,
    lifted: Sequence[Ref] = (),
    read: Sequence[Entry] | None = None,
    closed: Mapping[Ref, frozenset[Ref]] | None = None,
) -> Placement:
    closures = closed if closed is not None else _closures(_graph(entries))
    pulled: set[Ref] = set(lifted)
    if fixed is not None and fixed in unfinished:
        at = working.index(fixed)
        sunk = [k for k in working[:at] if fixed in closures[k]]
        if sunk:
            rest = [k for k in working if k not in sunk]
            at = rest.index(fixed if sink_below is None else sink_below)
            working = rest[: at + 1] + sunk + rest[at + 1:]
            pulled.update(sunk)
    pos = {k: i for i, k in enumerate(working)}
    done: set[Ref] = set()
    result: list[Ref] = []
    for ref in working:
        if ref in done:
            continue
        need = {q for q in closures[ref] if q in unfinished and q not in done}
        waiting = {q: len(closures[q] & need) for q in need}
        heap = [(pos[q], q) for q, n in waiting.items() if n == 0]
        heapq.heapify(heap)
        while heap:
            _, q = heapq.heappop(heap)
            result.append(q)
            done.add(q)
            pulled.add(q)
            for other in need:
                if other not in done and q in closures[other]:
                    waiting[other] -= 1
                    if waiting[other] == 0:
                        heapq.heappush(heap, (pos[other], other))
        result.append(ref)
        done.add(ref)
    current = {e.key: i for i, e in enumerate(entries)}
    as_read = {e.key: i for i, e in enumerate(read)} if read is not None else current
    final = {k: i for i, k in enumerate(result)}

    def was_before(k: Ref, y: Ref) -> bool:
        source = as_read if k in as_read and y in as_read else current
        return source[k] < source[y]

    carried = tuple(
        k for k in result
        if k in pulled and k != fixed
        and any(was_before(k, y) != (final[k] < final[y]) for y in current if y != k)
    )
    return Placement(tuple(result), carried)


def _after_working(order: Sequence[Ref], unfinished: AbstractSet[Ref], moved: Ref, anchor: Ref,
                   closures: Mapping[Ref, frozenset[Ref]]) -> tuple[list[Ref], list[Ref]]:
    """`order` with `moved` directly after `anchor`, and what it waits on from below the anchor, apart from what
    waits on the anchor, raised to just above the anchor; the raised entries are returned too."""
    rest = [k for k in order if k != moved]
    at = rest.index(anchor)
    lift = [q for q in rest[at + 1:] if q in closures[moved] and q in unfinished
            and not (anchor in unfinished and anchor in closures[q])]
    below = [k for k in rest[at + 1:] if k not in lift]
    return rest[:at] + lift + [anchor, moved] + below, lift


def _beside(entries: Sequence[Entry], unfinished: AbstractSet[Ref], placement: Placement, moved: Ref,
            anchor: Ref, side: str, closed: Mapping[Ref, frozenset[Ref]]) -> Placement:
    """`placement` with `moved` taken to directly `side` of `anchor` when settling raised the anchor, or what
    `moved` waits on, away from it: `moved` is put there and the list settled again around it, so what it
    waits on rises just above it. Kept only when it lands there; what the first settling carried stays carried."""
    step = 1 if side == "after" else -1
    order = list(placement.order)
    if order.index(moved) - order.index(anchor) == step:
        return placement
    if side == "after":
        working, lift = _after_working(order, unfinished, moved, anchor, closed)
    else:
        rest = [k for k in order if k != moved]
        at = rest.index(anchor)
        working, lift = rest[:at] + [moved] + rest[at:], []
    again = _settle(entries, working, unfinished, moved, lifted=[*lift, *placement.carried], closed=closed)
    if again.order.index(moved) - again.order.index(anchor) == step:
        return again
    return placement


def must_sit_between(entries: Sequence[Entry], unfinished: AbstractSet[Ref], order: Sequence[Ref], first: Ref,
                     second: Ref) -> list[Ref]:
    """The entries between `first` and `second` in `order` that every order keeping the rule, with `first` above
    `second`, puts between them: those that wait on `first` while `first` is unfinished and that `second` waits
    on while they are unfinished. In `order`'s order."""
    closed = closures(entries)
    at, to = order.index(first), order.index(second)
    return [k for k in order[at + 1:to]
            if first in unfinished and first in closed[k] and k in unfinished and k in closed[second]]


def _land_after(entries: Sequence[Entry], unfinished: AbstractSet[Ref], moved: Ref, anchor: Ref,
                closures: Mapping[Ref, frozenset[Ref]]) -> Placement:
    """`moved` directly after `anchor`. What it waits on that sits below the anchor and does not itself wait on
    the anchor rises to just above the anchor; what does wait on the anchor stays between the two."""
    working, lift = _after_working([e.key for e in entries], unfinished, moved, anchor, closures)
    placed = _settle(entries, working, unfinished, moved, lifted=lift, closed=closures)
    return _beside(entries, unfinished, placed, moved, anchor, "after", closures)


def _land_before(entries: Sequence[Entry], unfinished: AbstractSet[Ref], moved: Ref, anchor: Ref,
                 closures: Mapping[Ref, frozenset[Ref]]) -> Placement:
    """`moved` directly before `anchor`; the entries that wait on it and sit above it sink to just below the
    anchor, and what it waits on, like what the anchor waits on, rises to just above it."""
    rest = [e.key for e in entries if e.key != moved]
    at = rest.index(anchor)
    lift = [q for q in rest[at + 1:] if q in closures[anchor] and q in unfinished]
    below = [k for k in rest[at + 1:] if k not in lift]
    working = rest[:at] + lift + [moved, anchor] + below
    placed = _settle(entries, working, unfinished, moved, sink_below=anchor, lifted=lift, closed=closures)
    return _beside(entries, unfinished, placed, moved, anchor, "before", closures)


def _landed(placement: Placement, moved: Ref, anchor: Ref, side: str) -> Placement:
    order = list(placement.order)
    gap = order.index(moved) - order.index(anchor)
    if gap == (1 if side == "after" else -1):
        return dataclasses.replace(placement, landed=side)
    return placement


def place_before(
    entries: Sequence[Entry], unfinished: AbstractSet[Ref], moved: Ref, anchor: Ref
) -> Placement:
    """Directly before `anchor`, then what `moved` waits on rises above it and the entries that wait on
    `moved` and sit above it sink to just below `anchor`. When `anchor` is an unfinished entry `moved` waits
    on, `moved` goes directly after it instead (what else it waits on rises above the anchor), and `landed` is
    "after" when it got there."""
    _require(entries, moved, anchor)
    if moved == anchor:
        raise RankingError(f"{_name(moved)} cannot be moved relative to itself")
    _refuse_cycle(entries)
    closures = _closures(_graph(entries))
    if anchor in unfinished and anchor in closures[moved]:
        return _landed(_land_after(entries, unfinished, moved, anchor, closures), moved, anchor, "after")
    return _land_before(entries, unfinished, moved, anchor, closures)


def place_after(
    entries: Sequence[Entry], unfinished: AbstractSet[Ref], moved: Ref, anchor: Ref
) -> Placement:
    """Directly after `anchor`, then what `moved` waits on that sits below it rises to just above it and the
    entries that wait on `moved` and sit above it sink to just below `moved`. When `moved` is unfinished and
    `anchor` waits on it, `moved` goes directly before `anchor` instead (the entries waiting on it sink below
    the anchor), and `landed` is "before" when it got there."""
    _require(entries, moved, anchor)
    if moved == anchor:
        raise RankingError(f"{_name(moved)} cannot be moved relative to itself")
    _refuse_cycle(entries)
    closures = _closures(_graph(entries))
    if moved in unfinished and moved in closures[anchor]:
        return _landed(_land_before(entries, unfinished, moved, anchor, closures), moved, anchor, "before")
    return _land_after(entries, unfinished, moved, anchor, closures)


def settle(entries: Sequence[Entry], unfinished: AbstractSet[Ref], asked: Ref | None = None,
           read: Sequence[Entry] | None = None) -> Placement:
    """Repair every entry above an unfinished entry it waits on by raising what it waits on. `asked`, when
    given, keeps its place: entries above it that wait on it sink below it rather than it rising. `read`, when
    given, is the list as it was read; an entry is carried only if its order against another entry of `read`
    differs from there."""
    if asked is not None:
        _require(entries, asked)
    _refuse_cycle(entries)
    return _settle(entries, [e.key for e in entries], unfinished, asked, read=read)
