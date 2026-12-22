"""Pure graph model: edge maps, cycle/loop detection, containment queries.

Three graphs live here, each keyed its own way:

- **Containment (the scope graph)**: specs and tasks parent each other. A child
  names its parent in its ``parent`` sidecar string (``spec/<name>``,
  ``task/<name>``, or a bare ``<name>`` meaning ``task/<name>``); a parent may hold a ``child-order`` list
  of qualified ids, which only orders — membership is always the children's
  ``parent`` field. Functions in that section take a ``{"kind/name": sidecar}``
  dict.
- **Task dependencies**: a task's ``depends-on`` is a ``list[str]`` of bare task
  names. Functions in that section take a ``{name: sidecar}`` dict of tasks.
- **Design dependencies**: see the design-dependency section below.

This module is the single, **pure** interpreter of those edges — every function
takes a dict of sidecars (source of truth) and returns plain data. It never reads files, never
touches the index, and never raises on malformed input: a missing edge target is
simply an absent node (referential integrity is *not* enforced here, matching the
record model's shape-only contract).

The CLI's create/update/delete guards load the sidecars off disk, overlay the
in-flight record, and call into this module to decide whether a write would
introduce a ``depends-on`` cycle or a ``parent`` ancestor loop, and to list a
record's children/dependents for the completion and dependent-warning guards.

Guard-error shape: every graph guard — blocking error, non-blocking warning, and
the flow-out ritual reminder — is formatted through :func:`format_guard_message`
so all of them share one machine-parseable ``graph-guard [<guard>]: <message>``
shape on stderr (agents parse the bracketed guard tag to react programmatically).
Node ids are untrusted input to that shape — a stem that reached the vault by
git sync rather than the CLI never had its characters validated — so every one
of them is neutralized through :func:`format_node` (or :func:`format_node_path`
for a cycle/loop render) before it is interpolated. That keeps the two
invariants the output is parsed under: exactly one line per guard message, and
no terminal control sequences in it.

Design-dependency section: this module also carries the pure design side of a
second, unrelated dependency grammar — the ``depends-on`` sidecar entries a
``spec``/``adr`` record may carry, distinct from the task graph above. An entry
is a qualified id, ``kind/name``, optionally staged with ``@<status>`` (e.g.
``spec/foo@ready``); :func:`parse_dependency` splits one entry, never raising,
and :func:`evaluate_dependencies` reads a ``{qualified_id: sidecar}`` design
graph to report met/unmet with a reason per entry, in the order given. This
section imports :mod:`lore.record.model` for ``STATUS_VOCAB`` (to derive each
kind's success chain) — a one-directional dependency; ``model`` imports nothing
from here. The purity contract is unchanged: no file reads, no index, nothing
here ever raises on malformed input — a design graph missing a target, or a
target whose status is not the record's own true state, is just data.

The design graph also gets its own stage-blind cycle detection and reverse
scan — :func:`find_design_dependency_cycle` and :func:`design_dependents` —
mirroring :func:`find_dependency_cycle` and :func:`dependents` from the task
section above, keyed by qualified id instead of bare name and with any
``@stage`` tail stripped before a target is compared. Both entry points share
the same underlying DFS (:func:`_find_cycle_over_edges`) rather than
duplicating it; the task entry point's signature and behavior are unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple

from . import model as model_mod

#: Statuses that satisfy the parent-completion guard — a child in any of these is
#: "settled" and does not block its parent from completing.
TERMINAL_STATUSES: frozenset[str] = frozenset({"done", "dropped", "superseded"})

#: The stable prefix every graph-guard message carries (agents grep for it).
GUARD_ERROR_PREFIX = "graph-guard"


def format_node(node: str) -> str:
    """Render one graph node id for a guard message, neutralized.

    **Security-relevant.** A node id is a record's on-disk filename stem, and a
    stem is only validated when the record was written through the CLI. A
    record arriving in a ``shared: true`` vault by git sync never passes that
    validation, so its stem may hold a newline, an ANSI escape, or a
    well-formed counterfeit ``graph-guard [...]`` line. Interpolating one raw
    would break the two invariants the guard output is parsed under — one
    machine-parseable line per message, and no terminal control sequences — and
    let untrusted content forge a guard verdict on stderr.

    ``repr`` is the neutralizer: it escapes every non-printable character
    (newline, ESC, and the unicode separators/format characters ``str`` reports
    as unprintable) to a backslash sequence, so the result is always a single
    line of printable text. That is the same ``!r`` treatment every other
    interpolation in this module and in :mod:`guards` already applies; these
    helpers exist so the joined renders cannot drift away from it.
    """
    return repr(node)


def format_node_path(path: Sequence[str]) -> str:
    """Render a node path (a cycle or an ancestor loop) as ``'a' -> 'b' -> 'a'``.

    Every element goes through :func:`format_node`, so a hostile stem anywhere
    along the path cannot break the message out of its single line.
    """
    return " -> ".join(format_node(node) for node in path)


def format_guard_message(
    guard: str, message: str, offenders: Sequence[str] = ()
) -> str:
    """Format one graph-guard line in the shared machine-parseable shape.

    Shape: ``graph-guard [<guard>]: <message>`` with an optional ``: 'a', 'b'``
    offender tail when ``offenders`` is non-empty. All graph guards emit through
    here so agents parse a single stable prefix plus a bracketed ``<guard>`` tag
    off stderr — regardless of whether the line is a blocking error, a
    non-blocking warning, or the flow-out reminder.

    *offenders* are node ids — untrusted, per :func:`format_node` — so each is
    neutralized through that helper before it is joined. *message* is composed
    by the caller and is NOT neutralized here: a caller interpolating a node id
    into it owes it the same treatment, via ``!r`` or :func:`format_node_path`.
    """
    tail = ""
    if offenders:
        tail = ": " + ", ".join(format_node(offender) for offender in offenders)
    return f"{GUARD_ERROR_PREFIX} [{guard}]: {message}{tail}"


def _deps(sidecar: dict) -> list[str]:
    value = sidecar.get("depends-on")
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _parent(sidecar: dict) -> str | None:
    value = sidecar.get("parent")
    return value if isinstance(value, str) else None


# ---------------------------------------------------------------------------
# containment (the scope graph): spec and task parents, ordered children
# ---------------------------------------------------------------------------

#: Kinds that take part in containment: either may be a parent, either a child.
SCOPE_KINDS: frozenset[str] = frozenset({"spec", "task"})

#: Statuses that count a child as finished, per kind — the parent-completion
#: guard's predicate. A task finishes at done/dropped/superseded, a spec at
#: complete/dropped/superseded.
FINISHED_STATUSES: dict[str, frozenset[str]] = {
    "task": TERMINAL_STATUSES,
    "spec": frozenset({"complete", "dropped", "superseded"}),
}


def parse_parent(value: object) -> str | None:
    """Return the qualified id (``kind/name``) a ``parent`` value names, or ``None``.

    A parent is named ``spec/<name>`` or ``task/<name>``; a bare name (no
    ``/``) means ``task/<name>``. Anything else — another
    kind, a stage tail, an empty half, a nested path, a non-string — names no
    scope and reads as ``None``, never raising.
    """
    if not isinstance(value, str) or not value or "@" in value:
        return None
    if "/" not in value:
        return f"task/{value}"
    kind, _, name = value.partition("/")
    if kind not in SCOPE_KINDS or not name or "/" in name:
        return None
    return value


def _name_key(qualified_id: str) -> tuple[str, str]:
    """Sort key for listing children "by name": the name, then the kind."""
    kind, _, name = qualified_id.partition("/")
    return name, kind


def parent_edges(graph: dict[str, dict]) -> dict[str, str]:
    """Return ``{qualified_id: parent_qualified_id}`` over a scope graph.

    *graph* is keyed by qualified id (``task/x``, ``spec/y``). Nodes with no
    parent, or one :func:`parse_parent` cannot read, are omitted.
    """
    edges: dict[str, str] = {}
    for qid, sidecar in graph.items():
        parent = parse_parent(_parent(sidecar))
        if parent is not None:
            edges[qid] = parent
    return edges


def children(graph: dict[str, dict], qualified_id: str) -> list[str]:
    """Return the qualified ids whose parent is *qualified_id*, sorted by name."""
    return sorted(
        (qid for qid, parent in parent_edges(graph).items() if parent == qualified_id),
        key=_name_key,
    )


def order_children(order: object, kids: Sequence[str]) -> list[str]:
    """Return *kids* in the order *order* gives them.

    *order* is a parent's ``child-order`` list. It only orders: membership is
    *kids* (the records whose ``parent`` names this one). Entries naming a
    record that is not a child — one that moved to another parent, or was
    deleted — are skipped, as is a repeat. Children the order does not name
    follow the ordered ones, by name.
    """
    kid_set = set(kids)
    ordered: list[str] = []
    if isinstance(order, list):
        for entry in order:
            if isinstance(entry, str) and entry in kid_set and entry not in ordered:
                ordered.append(entry)
    rest = sorted(kid_set.difference(ordered), key=_name_key)
    return ordered + rest


def ordered_children(graph: dict[str, dict], qualified_id: str) -> list[str]:
    """Return *qualified_id*'s children in its ``child-order`` (see :func:`order_children`)."""
    order = graph.get(qualified_id, {}).get("child-order")
    return order_children(order, children(graph, qualified_id))


def ordered_children_map(graph: dict[str, dict]) -> dict[str, list[str]]:
    """Return ``{parent: children}`` for every parent, each list in its ``child-order``.

    The whole-graph form of :func:`ordered_children`, for a caller that walks a
    subtree: one pass over the graph instead of one per node visited.
    """
    kids: dict[str, list[str]] = {}
    for child, parent in parent_edges(graph).items():
        kids.setdefault(parent, []).append(child)
    return {
        parent: order_children(graph.get(parent, {}).get("child-order"), names)
        for parent, names in kids.items()
    }


def dependency_ids(qualified_id: str, sidecar: dict) -> list[str]:
    """Return the qualified ids *sidecar*'s ``depends-on`` names, in the order written.

    A task's entries are bare task names; a spec's are ``kind/name[@stage]``, whose
    stage is dropped.
    """
    if qualified_id.partition("/")[0] == "task":
        return [f"task/{name}" for name in _deps(sidecar)]
    return _design_deps(sidecar)


def next_in_scope(graph: dict[str, dict], root: str) -> str | None:
    """Return the qualified id of the one record to do next beneath *root*, or ``None``.

    Walks the tree in each parent's order (:func:`ordered_children_map`). Next is
    the first record with no children of its own that is not finished, not in
    progress, and has every dependency finished (:data:`FINISHED_STATUSES`).

    - A dropped or superseded child is passed over with everything beneath it, and
      does not count as a child. Work still in progress beneath one does keep the
      records above it in progress, so none of them is next.
    - A dependency on a record the graph does not hold is unfinished. A spec's
      dependency on a stage of another spec waits for that spec to finish. One on
      a kind outside :data:`SCOPE_KINDS`, such as a decision record, is ignored.
    - *root* itself is never the answer, and a finished root has none: nothing is
      left to do in it, whatever its children's statuses say.

    Outpost's In flight tab applies the same rule in the browser
    (``web/src/lib/inFlight.ts`` in the Outpost repository): change both together.
    """
    # A record has one parent, so any loop reachable from root runs through root;
    # leaving root out of the children is what makes the walk end.
    kids = {
        parent: [child for child in names if child != root]
        for parent, names in ordered_children_map(graph).items()
    }

    def _status(qid: str) -> str | None:
        value = graph.get(qid, {}).get("status")
        return value if isinstance(value, str) else None

    def _finished(qid: str) -> bool:
        return _status(qid) in FINISHED_STATUSES[qid.partition("/")[0]]

    def _moving(qid: str) -> bool:
        return _status(qid) == "in-progress" or any(_moving(kid) for kid in kids.get(qid, []))

    def _waits(qid: str) -> bool:
        targets = (parse_parent(dep.partition("@")[0]) for dep in _deps(graph[qid]))
        return any(target is not None and not _finished(target) for target in targets)

    def _shown(qid: str) -> list[str]:
        return [kid for kid in kids.get(qid, []) if _status(kid) not in FAILURE_STATUSES]

    def _first(qid: str) -> str | None:
        for kid in _shown(qid):
            if _shown(kid):
                found = _first(kid)
                if found is not None:
                    return found
            elif not (_finished(kid) or _moving(kid) or _waits(kid)):
                return kid
        return None

    return None if _finished(root) else _first(root)


def leaves(graph: dict[str, dict]) -> list[str]:
    """Return the qualified ids with no children (containment leaves), sorted."""
    parented = set(parent_edges(graph).values())
    return sorted(qid for qid in graph if qid not in parented)


def non_terminal_children(graph: dict[str, dict], qualified_id: str) -> list[str]:
    """Return *qualified_id*'s children that are not finished, sorted by name.

    The parent-completion guard's predicate: a parent may only complete when this
    list is empty. "Finished" is per the child's kind (:data:`FINISHED_STATUSES`).
    """
    return [
        child for child in children(graph, qualified_id)
        if graph[child].get("status")
        not in FINISHED_STATUSES.get(child.partition("/")[0], TERMINAL_STATUSES)
    ]


def find_ancestor_loop(graph: dict[str, dict], start: str) -> list[str] | None:
    """Return a ``parent`` ancestor loop over a scope graph as a closed path, or ``None``.

    Walks the parent chain up from the qualified id *start*. A revisited node
    closes a loop — ``["task/a", "task/a"]`` for a self-parent,
    ``["task/a", "spec/b", "task/a"]`` for a two-level loop. A chain that
    terminates (no parent, an unreadable one, or a target absent from the graph)
    is loop-free.
    """
    path = [start]
    seen = {start}
    current = start
    while True:
        parent = parse_parent(_parent(graph.get(current, {})))
        if parent is None:
            return None
        if parent in seen:
            return path[path.index(parent):] + [parent]
        path.append(parent)
        seen.add(parent)
        current = parent


# ---------------------------------------------------------------------------
# the task dependency graph: bare task names, ``depends-on`` edges
# ---------------------------------------------------------------------------


def depends_on_edges(graph: dict[str, dict]) -> dict[str, list[str]]:
    """Return ``{name: [dep, …]}`` for every node (empty list when it has none)."""
    return {name: _deps(sidecar) for name, sidecar in graph.items()}


def dependents(graph: dict[str, dict], name: str) -> list[str]:
    """Return the names whose ``depends-on`` contains *name*, sorted."""
    return sorted(n for n, sc in graph.items() if name in _deps(sc))


def runnable(graph: dict[str, dict]) -> list[str]:
    """Return the names that are ``ready`` with every dependency ``done``, sorted.

    A missing dependency target is treated as *not* done (conservative), so a
    ready task blocked on a dangling reference is not reported runnable.
    """
    result: list[str] = []
    for name, sidecar in graph.items():
        if sidecar.get("status") != "ready":
            continue
        if all(graph.get(dep, {}).get("status") == "done" for dep in _deps(sidecar)):
            result.append(name)
    return sorted(result)


# ---------------------------------------------------------------------------
# cycle detection
# ---------------------------------------------------------------------------


def find_dependency_cycle(
    graph: dict[str, dict], start: str | None = None
) -> list[str] | None:
    """Return a ``depends-on`` cycle as a closed path, or ``None`` if acyclic.

    Follows ``depends-on`` edges. When *start* is given, only cycles reachable
    from that node are searched (the write-guard case: only the in-flight node's
    edges changed) — and a cycle is only reported if it actually **contains**
    *start*, so a pre-existing cycle elsewhere in the graph (reachable from, but
    not passing through, *start*) is never misattributed to the in-flight write.
    The returned path repeats its entry node at both ends — e.g. ``["a", "b",
    "a"]`` for ``a → b → a`` — so a caller can render the loop verbatim.
    Dangling dependency targets are treated as edge-free leaves.
    """
    return _find_cycle_over_edges(depends_on_edges(graph), start)


def _find_cycle_over_edges(
    edges: dict[str, list[str]], start: str | None
) -> list[str] | None:
    origins = [start] if start is not None else list(edges)
    visited: set[str] = set()
    for origin in origins:
        found = _dfs_cycle(origin, edges, [], set(), visited)
        if found is not None:
            if start is not None and start not in found:
                continue
            return found
    return None


def _dfs_cycle(
    node: str,
    edges: dict[str, list[str]],
    path: list[str],
    on_path: set[str],
    visited: set[str],
) -> list[str] | None:
    path.append(node)
    on_path.add(node)
    for nxt in edges.get(node, []):
        if nxt in on_path:
            return path[path.index(nxt):] + [nxt]
        if nxt not in visited:
            found = _dfs_cycle(nxt, edges, path, on_path, visited)
            if found is not None:
                return found
    on_path.discard(node)
    path.pop()
    visited.add(node)
    return None


# ---------------------------------------------------------------------------
# design dependency grammar + evaluator (spec/adr ``depends-on``)
# ---------------------------------------------------------------------------

#: Kinds whose ``depends-on`` entries this grammar parses. ``task`` deliberately
#: stays outside it — task edges are bare names, owned by the section above.
DESIGN_KINDS: frozenset[str] = frozenset({"spec", "adr"})

#: Statuses that mean a design record failed rather than progressed, shared
#: across every design kind. A target at one of these is never "met", no
#: matter what stage a dependency entry asked for.
FAILURE_STATUSES: frozenset[str] = frozenset({"superseded", "dropped"})

#: Per-kind success chain, derived from :data:`model.STATUS_VOCAB` by dropping
#: the trailing failure statuses — never hand-listed, so a ``STATUS_VOCAB`` edit
#: moves the chain automatically. Order is preserved from ``STATUS_VOCAB``. A
#: vocabulary of nothing but failure statuses derives an EMPTY chain; the
#: evaluator handles that degenerately rather than raising.
SUCCESS_CHAINS: dict[str, tuple[str, ...]] = {
    kind: tuple(status for status in model_mod.STATUS_VOCAB[kind] if status not in FAILURE_STATUSES)
    for kind in DESIGN_KINDS
}

#: :func:`parse_dependency` error codes — the closed public set
#: :attr:`ParsedDependency.error` is drawn from, one per rejected entry
#: shape. Public because the guard policy branches on them by name.
ERR_NO_KIND = "no-kind"
ERR_TASK_KIND = "task-kind"
ERR_UNKNOWN_KIND = "unknown-kind"
ERR_UNKNOWN_STAGE = "unknown-stage"
ERR_FAILURE_STAGE = "failure-stage"

#: :func:`evaluate_dependencies` reason codes for an unmet dependency.
REASON_MISSING = "missing"
REASON_SHORT_OF_STAGE = "short-of-stage"
REASON_TARGET_FAILED = "target-failed"


class ParsedDependency(NamedTuple):
    """One parsed ``depends-on`` entry from a spec/adr sidecar.

    ``kind``/``name`` are populated whenever the entry could be split on a
    ``/`` (even when that split is itself the rejection, e.g. an unknown
    kind), so a caller reporting the rejection still has something to name.
    ``stage`` is the ``@``-tail verbatim, or ``None`` when the entry carried
    none — including on error, and including on an otherwise-valid unqualified
    entry (never normalized to the chain end; that normalization is the
    evaluator's job, not the parser's). ``error`` is ``None`` for an accepted
    entry, else one of the closed :data:`ERR_NO_KIND` / :data:`ERR_TASK_KIND` /
    :data:`ERR_UNKNOWN_KIND` / :data:`ERR_UNKNOWN_STAGE` / :data:`ERR_FAILURE_STAGE`
    set, one code per rejected shape.
    """

    kind: str | None
    name: str | None
    stage: str | None
    error: str | None


def parse_dependency(entry: object) -> ParsedDependency:
    """Split one ``depends-on`` entry into ``kind/name[@stage]``, never raising.

    Accepts ``kind/name`` and ``kind/name@stage`` where ``kind`` is a design
    kind (``spec``/``adr``) and, when given, ``stage`` is a status on that
    kind's success chain. Rejects, with a distinct ``error`` code each:

    - a bare name with no ``/`` (``no-kind``) — also the catch-all for any
      entry too malformed to split (not a string, an empty kind or name half);
    - a ``task/`` target (``task-kind``) — task edges are a separate grammar,
      never this one;
    - any other kind prefix outside :data:`DESIGN_KINDS` (``unknown-kind``);
    - a ``@stage`` absent from the target kind's ``STATUS_VOCAB`` entirely
      (``unknown-stage``);
    - a ``@stage`` that names a failure status (``failure-stage``) — a
      dependency cannot require a status that means the target failed.
    """
    if not isinstance(entry, str) or "/" not in entry:
        name = entry if isinstance(entry, str) else None
        return ParsedDependency(None, name, None, ERR_NO_KIND)
    kind_part, _, rest = entry.partition("/")
    name_part, has_stage, stage_part = rest.partition("@")
    stage = stage_part if has_stage else None
    if not kind_part or not name_part:
        return ParsedDependency(kind_part or None, name_part or None, stage, ERR_NO_KIND)
    if kind_part == "task":
        return ParsedDependency(kind_part, name_part, stage, ERR_TASK_KIND)
    if kind_part not in DESIGN_KINDS:
        return ParsedDependency(kind_part, name_part, stage, ERR_UNKNOWN_KIND)
    if stage is not None:
        if stage not in model_mod.STATUS_VOCAB.get(kind_part, ()):
            return ParsedDependency(kind_part, name_part, stage, ERR_UNKNOWN_STAGE)
        if stage in FAILURE_STATUSES:
            return ParsedDependency(kind_part, name_part, stage, ERR_FAILURE_STAGE)
    return ParsedDependency(kind_part, name_part, stage, None)


class DependencyStatus(NamedTuple):
    """The met/unmet verdict for one ``depends-on`` entry against a design graph.

    ``reason`` is always a non-empty, human-readable string; ``reason_code`` is
    ``None`` when ``met`` is ``True`` and otherwise one of ``"missing"``
    (no target at that qualified id), ``"short-of-stage"`` (the target exists
    but its status is earlier on the chain than required, or is not on the
    chain/failure-set at all — a malformed sidecar, or a kind whose derived
    chain is empty, reads unmet, conservatively),
    or ``"target-failed"`` (the target's status is a failure status, regardless
    of what stage the entry asked for).
    """

    kind: str | None
    name: str | None
    stage: str | None
    met: bool
    reason: str
    reason_code: str | None


def evaluate_dependencies(
    design_graph: dict[str, dict], entries: Sequence[str]
) -> list[DependencyStatus]:
    """Evaluate each ``depends-on`` *entries* string against *design_graph*.

    *design_graph* is a ``{"kind/name": sidecar}`` dict — the vault's spec/adr
    sidecars, source of truth, in the same shape the task graph above takes
    (just keyed by qualified id instead of bare name). Returns one
    :class:`DependencyStatus` per entry, in the order given — never a map keyed
    by the raw entry, so duplicate entries each get their own status. An entry
    that fails :func:`parse_dependency` reads unmet with ``reason_code ==
    "missing"``, since no target can be resolved for it. Reason strings
    interpolate the target's qualified id (kind and name) exactly as they
    appear in the entry — no escaping, no charset check — a stem that reached
    the vault by any route other than the CLI's own slugifier round-trips
    unaltered; a caller rendering the reason somewhere unsafe must escape it.
    """
    return [_evaluate_one(design_graph, entry) for entry in entries]


def _evaluate_one(design_graph: dict[str, dict], entry: str) -> DependencyStatus:
    parsed = parse_dependency(entry)
    if parsed.error is not None:
        return DependencyStatus(
            parsed.kind,
            parsed.name,
            parsed.stage,
            False,
            f"{entry!r} is not a resolvable dependency ({parsed.error})",
            REASON_MISSING,
        )
    qualified_id = f"{parsed.kind}/{parsed.name}"
    target = design_graph.get(qualified_id)
    if target is None:
        return DependencyStatus(
            parsed.kind,
            parsed.name,
            parsed.stage,
            False,
            f"{qualified_id} was not found in the vault",
            REASON_MISSING,
        )
    status = target.get("status")
    if status in FAILURE_STATUSES:
        return DependencyStatus(
            parsed.kind,
            parsed.name,
            parsed.stage,
            False,
            f"{qualified_id} is {status}",
            REASON_TARGET_FAILED,
        )
    # Membership is decided before the chain end is read, so a kind whose chain
    # derived empty (every status in its vocabulary is a failure status) falls
    # into the not-on-the-chain branch instead of indexing an empty tuple —
    # unmet with a reason, never an exception, per the module's purity contract.
    chain = SUCCESS_CHAINS[parsed.kind]
    if status not in chain:
        return DependencyStatus(
            parsed.kind,
            parsed.name,
            parsed.stage,
            False,
            f"{qualified_id} has status {status!r}, which is not on the {parsed.kind} success chain",
            REASON_SHORT_OF_STAGE,
        )
    required_stage = parsed.stage if parsed.stage is not None else chain[-1]
    if chain.index(status) < chain.index(required_stage):
        return DependencyStatus(
            parsed.kind,
            parsed.name,
            parsed.stage,
            False,
            f"{qualified_id} is at {status!r}, short of required stage {required_stage!r}",
            REASON_SHORT_OF_STAGE,
        )
    return DependencyStatus(
        parsed.kind,
        parsed.name,
        parsed.stage,
        True,
        f"{qualified_id} is at {status!r}, satisfying {required_stage!r}",
        None,
    )


# ---------------------------------------------------------------------------
# design-graph cycle/dependents — stage-blind, sharing the task DFS
# ---------------------------------------------------------------------------


def _design_deps(sidecar: dict) -> list[str]:
    """Return *sidecar*'s ``depends-on`` targets, each reduced to its qualified
    id — any ``@stage`` tail stripped, ``kind/name`` kept as given.

    Deliberately does not route through :func:`parse_dependency`: cycle
    detection and the dependents scan only need the ``kind/name`` half of an
    entry, not a validity verdict on its stage. An entry that is not even
    shaped like ``kind/name`` (no ``/``, or a ``task/`` target) still reduces
    to *something* here — it simply never matches a real node in the design
    graph, so it behaves exactly like a dangling target.
    """
    value = sidecar.get("depends-on")
    if not isinstance(value, list):
        return []
    return [item.partition("@")[0] for item in value if isinstance(item, str)]


def design_depends_on_edges(design_graph: dict[str, dict]) -> dict[str, list[str]]:
    """Return ``{qualified_id: [qualified_id, …]}`` with every ``@stage`` tail
    stripped — the design-graph analogue of :func:`depends_on_edges`."""
    return {qid: _design_deps(sidecar) for qid, sidecar in design_graph.items()}


def find_design_dependency_cycle(
    design_graph: dict[str, dict], start: str | None = None
) -> list[str] | None:
    """Return a stage-blind ``depends-on`` cycle over *design_graph*, or ``None``.

    *design_graph* is keyed by qualified id (``kind/name``, e.g. ``"spec/foo"``)
    the same shape :func:`evaluate_dependencies` takes. A dependency entry's
    ``@stage`` tail is stripped before comparison, so ``spec/a@ready`` and
    ``spec/a`` reduce to the same node and a cycle through differently-staged
    edges is still found. Kind is never stripped — ``spec/foo`` and ``adr/foo``
    stay distinct nodes throughout.

    Shares the same DFS as :func:`find_dependency_cycle`, over
    :func:`design_depends_on_edges` instead of :func:`depends_on_edges`, so the
    two entry points differ only in how an edge target is reduced to a node
    id. Same *start*-scoping, same misattribution guard, same closed-path
    shape, and the same dangling-target-is-a-leaf behavior — see
    :func:`find_dependency_cycle` for the full contract.
    """
    return _find_cycle_over_edges(design_depends_on_edges(design_graph), start)


def design_dependents(design_graph: dict[str, dict], qualified_id: str) -> list[str]:
    """Return the qualified ids whose ``depends-on`` contains *qualified_id*,
    sorted — the design-graph analogue of :func:`dependents`.

    Matches on the full qualified id with any ``@stage`` tail stripped from
    each candidate edge, so an entry like ``spec/foo@ready`` still counts as a
    dependent of ``spec/foo``. Kind is part of the match — ``spec/foo``'s
    dependents never include an edge that targets ``adr/foo``.
    """
    return sorted(
        qid for qid, sidecar in design_graph.items() if qualified_id in _design_deps(sidecar)
    )
