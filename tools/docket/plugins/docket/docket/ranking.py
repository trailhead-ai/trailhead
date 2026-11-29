"""The docket ordering rule: one pure module, no I/O, that every change command and the report share.

Vocabulary. Refs are the store's `(kind, slug)` pairs. `entries` is a list's entries in order; only each
entry's `key` and `depends_on` are read. `unfinished` is the set of refs whose record is not finished (a
record that does not resolve, or whose status could not be read, belongs in it: it still holds what waits
on it). This module has no status vocabulary of its own; callers decide which refs are unfinished.

An entry *waits on* another when a chain of stored dependencies leads from the first to the second, through
entries of any status, along entries that are in the list. A ref to an entry that is not in the list is
ignored everywhere. The rule: every entry sits below every unfinished entry it waits on.

Contracts.
- `waits_on`: the closure just described, never including the entry itself.
- `find_cycle`: the first cycle found, as the ordered refs [a, b, c] meaning a waits on b waits on c waits
  on a, rotated to begin at the member listed first; None when there is none.
- `out_of_order` / `validate_order`: each (entry, waited-on) pair where the entry sits above an unfinished
  entry it waits on; `validate_order` raises `CycleError` for a cycle, else `OutOfOrderError` naming the pairs.
- Placements (`place_dependency`, `place_top`, `place_before`, `place_after`) and `settle` return a
  `Placement`: the new order, the entries carried (other than the asked one), and a reason when the asked
  place could not be honoured. A carried entry is one a placement raised above, or sank below, entries it was
  not before; an entry merely displaced by that is not carried.
    * place_dependency: the dependent keeps its place (the dependency is already stored in `entries`); the
      unfinished entries it waits on that sit below it rise to just above it, keeping their relative order.
    * place_top: the unfinished entries the moved entry waits on lead the list in their relative order, the
      moved entry directly below them.
    * place_before: directly before the anchor, then what the moved entry waits on rises above it. When the
      anchor is an unfinished entry it waits on, it lands directly after the anchor and says why.
    * place_after: directly after the anchor, then the entries that wait on it and sit above it sink to just
      below it. When the moved entry is unfinished and the anchor waits on it, it lands directly before the
      anchor and says why.
    * settle: repairs every remaining entry above something it waits on by raising what it waits on, in list
      order; the asked entry keeps its place, so an entry above it that waits on it sinks instead of the
      asked entry rising. Where a carried set is itself out of order, a stable topological order keyed on
      current position decides it.
  Entries not linked to the moved entry by a chain keep their relative order when the list was right to begin
  with. A finished entry holds nothing; an unknown or missing one does.
- A list whose dependencies form a cycle refuses every placement and `settle` with `CycleError` before any
  ordering is attempted; no cycle means every operation terminates.
"""
from __future__ import annotations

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


class OutOfOrderError(RankingError):
    """Entries sit above unfinished entries they wait on; `pairs` is each (entry, waited-on)."""

    def __init__(self, pairs: Sequence[tuple[Ref, Ref]]):
        self.pairs = list(pairs)
        listed = "; ".join(f"{_name(a)} is above {_name(b)}, which it waits on" for a, b in self.pairs)
        super().__init__(f"entries out of order: {listed}")


class UnknownEntryError(RankingError):
    """A moved or anchor entry that is not in the list."""


@dataclass(frozen=True)
class Placement:
    """order: the whole new order. carried: entries other than the asked one that were moved, in new order.
    reason: why the asked place was not honoured, or None."""

    order: tuple[Ref, ...]
    carried: tuple[Ref, ...] = ()
    reason: str | None = None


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


def waits_on(entries: Sequence[Entry], ref: Ref) -> frozenset[Ref]:
    """Every entry in the list that `ref` waits on through any chain of stored dependencies, whatever the
    status of the entries in between. Refs to entries not in the list are ignored; `ref` is never in it."""
    graph = _graph(entries)
    if ref not in graph:
        return frozenset()
    return _closures({k: graph[k] for k in graph})[ref]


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


def out_of_order(entries: Sequence[Entry], unfinished: AbstractSet[Ref]) -> list[tuple[Ref, Ref]]:
    """Each (entry, waited-on) where the entry sits above an unfinished entry it waits on, in list order of
    the entry and then of the waited-on."""
    graph = _graph(entries)
    closures = _closures(graph)
    pos = {e.key: i for i, e in enumerate(entries)}
    found = []
    for e in entries:
        late = [w for w in closures[e.key] if w in unfinished and pos[w] > pos[e.key]]
        found.extend((e.key, w) for w in sorted(late, key=pos.__getitem__))
    return found


def validate_order(entries: Sequence[Entry], unfinished: AbstractSet[Ref]) -> None:
    """Refuse a whole order that holds a cycle (`CycleError`) or puts an entry above an unfinished entry it
    waits on (`OutOfOrderError`, naming every such pair)."""
    _refuse_cycle(entries)
    pairs = out_of_order(entries, unfinished)
    if pairs:
        raise OutOfOrderError(pairs)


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
    reason: str | None = None,
    sink_below: Ref | None = None,
) -> Placement:
    closures = _closures(_graph(entries))
    pulled: set[Ref] = set()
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
    original = {e.key: i for i, e in enumerate(entries)}
    final = {k: i for i, k in enumerate(result)}
    carried = tuple(
        k for k in result
        if k in pulled and k != fixed
        and any((original[k] < original[y]) != (final[k] < final[y]) for y in original if y != k)
    )
    return Placement(tuple(result), carried, reason)


def place_dependency(entries: Sequence[Entry], unfinished: AbstractSet[Ref], dependent: Ref) -> Placement:
    """`entries` already holds the new dependency. The dependent keeps its place; the unfinished entries it
    waits on that sit below it rise to just above it in their relative order."""
    _require(entries, dependent)
    _refuse_cycle(entries)
    return _settle(entries, [e.key for e in entries], unfinished, dependent)


def place_top(entries: Sequence[Entry], unfinished: AbstractSet[Ref], moved: Ref) -> Placement:
    """The unfinished entries `moved` waits on lead the list in their relative order, then `moved`."""
    _require(entries, moved)
    _refuse_cycle(entries)
    working = [moved] + [e.key for e in entries if e.key != moved]
    return _settle(entries, working, unfinished, moved)


def _insert(entries: Sequence[Entry], moved: Ref, anchor: Ref, after: bool) -> list[Ref]:
    rest = [e.key for e in entries if e.key != moved]
    at = rest.index(anchor)
    return rest[: at + after] + [moved] + rest[at + after:]


def place_before(
    entries: Sequence[Entry], unfinished: AbstractSet[Ref], moved: Ref, anchor: Ref
) -> Placement:
    """Directly before `anchor`, then what `moved` waits on rises above it and the entries that wait on
    `moved` and sit above it sink to just below `anchor`. When `anchor` is an unfinished
    entry `moved` waits on, `moved` lands directly after it and the placement carries the reason."""
    _require(entries, moved, anchor)
    if moved == anchor:
        raise RankingError(f"{_name(moved)} cannot be moved relative to itself")
    _refuse_cycle(entries)
    closures = _closures(_graph(entries))
    if anchor in unfinished and anchor in closures[moved]:
        reason = f"{_name(moved)} waits on {_name(anchor)}, so it was placed directly after it, not before"
        return _settle(entries, _insert(entries, moved, anchor, True), unfinished, moved, reason)
    return _settle(entries, _insert(entries, moved, anchor, False), unfinished, moved, sink_below=anchor)


def place_after(
    entries: Sequence[Entry], unfinished: AbstractSet[Ref], moved: Ref, anchor: Ref
) -> Placement:
    """Directly after `anchor`, then the entries that wait on `moved` and sit above it sink to just below it.
    When `moved` is unfinished and `anchor` waits on it, `moved` lands directly before `anchor` and the
    placement carries the reason."""
    _require(entries, moved, anchor)
    if moved == anchor:
        raise RankingError(f"{_name(moved)} cannot be moved relative to itself")
    _refuse_cycle(entries)
    closures = _closures(_graph(entries))
    if moved in unfinished and moved in closures[anchor]:
        reason = f"{_name(anchor)} waits on {_name(moved)}, so it was placed directly before it, not after"
        return _settle(entries, _insert(entries, moved, anchor, False), unfinished, moved, reason)
    return _settle(entries, _insert(entries, moved, anchor, True), unfinished, moved)


def settle(entries: Sequence[Entry], unfinished: AbstractSet[Ref], asked: Ref | None = None) -> Placement:
    """Repair every entry above an unfinished entry it waits on by raising what it waits on. `asked`, when
    given, keeps its place: entries above it that wait on it sink below it rather than it rising."""
    if asked is not None:
        _require(entries, asked)
    _refuse_cycle(entries)
    return _settle(entries, [e.key for e in entries], unfinished, asked)
