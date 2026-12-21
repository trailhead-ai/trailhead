"""Graph guard policy — orchestrates the pure graph checks over a write.

The decision layer between the on-disk record sidecars and the pure algorithms in
:mod:`graph`. For a create/update/delete it loads the vault's sidecars, overlays
the in-flight record, decides WHICH checks run for the operation's shape, and
classifies each outcome as a blocking error (nothing is written) or a
non-blocking notice (printed only on a successful op). The cycle/loop/containment
math lives in :mod:`graph` (pure, dict-in/dict-out); this module owns the vault
I/O and the error-vs-notice policy.

Three graphs, one entry point: :func:`evaluate_task_guards` polices the ``task``
dependency graph (bare task names, ``depends-on``),
:func:`evaluate_design_guards` the spec/adr design graph (qualified
``kind/name[@stage]`` dependencies), and :func:`evaluate_scope_guards` the
containment graph specs and tasks share (``parent`` and ``child-order``, keyed
by qualified id).
:func:`evaluate_graph_guards` is the dispatcher every caller uses — it routes by
kind and is a ``([], [])`` no-op for a kind that carries neither graph. No kind
carries both, so exactly one policy ever runs. :func:`evaluate_supersedes_guard`
runs unconditionally alongside that dispatch, for every kind: unlike
``depends-on``/``parent``, ``supersedes`` is ungated and carries no cycle guard
of its own — only format and self-edge are checked here.
:func:`evaluate_supersede_pairing` is the verb-level counterpart: it judges a whole
predecessor/successor pair (kind has a ``superseded`` status, neither side dead,
no cycle through ``supersedes`` edges, frozen-to-frozen for adr/spec/decision) for
``lore record supersede`` and is not part of the per-write dispatch.

The freeze: :func:`check_frozen_record` runs from :func:`evaluate_graph_guards`
for every kind, ahead of the kind-specific policy, so a refused write never pays
for a graph load. It judges the record's PRIOR status against the per-kind table
:data:`FROZEN_STATUSES` (adr ``active``/``superseded``/``dropped``; spec
``ready`` and later; every decision status; task ``done``/``dropped``/``superseded``)
and compares authored content — the body minus a spec's ``## Follow-ups`` — so
only that section passes a plain update. Refusals are ``[frozen-body]`` and ``[frozen-status]`` and name
``lore record amend``, the one write that may change a frozen body, and
``lore record supersede`` for a change of scope.

The supersession door: ``superseded`` is reached only through ``lore record
supersede``. :func:`check_superseded_status` runs from :func:`evaluate_graph_guards`
and refuses (``[superseded-status]``) a write the predicate
:func:`refuses_superseded_write` flags — one that sets ``superseded``, or leaves a
record ``superseded`` that was not. The verb passes ``allow_superseded_status=True``
from Python; no flag, environment variable or config key reaches that parameter.

Guard-message shape: every line — blocking error, non-blocking warning, ritual
reminder — is formatted through :func:`graph.format_guard_message` so agents
parse one machine-parseable ``graph-guard [<guard>]: <message>`` shape off stderr.
A guard with a counterpart on the other graph carries a namespaced tag
(``design-depends-on-cycle`` vs ``depends-on-cycle``) so the bracketed tag alone
says which graph rejected the write.

**Output-neutralization posture.** Node ids in these messages are filename
stems, and a stem is only character-validated when its record was written
through the CLI — a record synced into a ``shared: true`` vault by git never
was. Every node id therefore reaches a message through
:func:`graph.format_node` / :func:`graph.format_node_path` (or a plain ``!r``),
never raw, on BOTH graphs. Without that, a stem carrying a newline plus a
counterfeit ``graph-guard [...]`` line would forge an extra verdict on stderr
and a stem carrying an ANSI escape would colour a terminal reading it — both
against a threat model in which agents drive this CLI and parse its stderr.

Merged record vs. supplied values: every guard judges the merged record — what
would land on disk — except the task-edge FORM check, which judges only the
``depends-on`` values the write itself supplies (``supplied_depends_on``). That
rule postdates the data it reads, so a record already holding a prefixed entry
would otherwise be frozen: every later write to it, down to a plain status
flip, would be rejected for a value that write never touched. Confinement is
never narrowed this way — an unsafe reference is unsafe whoever wrote it.

Edge confinement: :func:`confine_edge_reference` is kind-parameterized — it
confines a bare record NAME under a caller-supplied kind, never a hardcoded one.
Its ordering contract is security-relevant: an edge grammar that qualifies its
own target must be split and kind-validated before confinement runs, so a
rejection always names the part that was actually unsafe.

Design-graph loader: :func:`load_design_sidecars` reads the vault's spec/adr
sidecars into the ``{"kind/name": sidecar}`` shape :mod:`graph`'s design-side
functions consume — the read half of the same source-of-truth contract
:func:`load_task_sidecars` gives the task graph. Both are warning-dropping
views of :func:`load_kind_sidecars_with_warnings`, which is public for a
read-only caller that must REPORT what it could not read rather than degrade
silently; keeping one implementation is what keeps the kind-directory and
sidecars-never-bodies invariants from drifting between them.
"""

from __future__ import annotations

import json
import os
import re
from collections import deque
from collections.abc import Callable
from pathlib import Path

from . import graph as graph_mod
from . import model as record_model
from . import sections as sections_mod
from . import store as record_store_mod

# A ``## Flow-out`` markdown heading (the completion-ritual section). Matched
# loosely — any heading level ≥ 2, case-insensitive — so the reminder fires only
# when the parent body genuinely lacks the knowledge-flow-out checklist.
_FLOW_OUT_RE = re.compile(r"(?im)^\s*#{2,}\s+flow-out\b")

# Sidecars are small metadata, not bulk content — every sidecar across every
# configured vault measured under 1.3 KB. 1 MiB gives that real distribution
# roughly 800x headroom for legitimate growth while still refusing a
# multi-hundred-MB payload before it is ever read into memory: a size this far
# outside the observed range is read as hostile or corrupt, not as data worth
# waiting on.
_MAX_SIDECAR_BYTES = 1_048_576


def body_has_flow_out(body: str) -> bool:
    """True iff *body* contains a ``## Flow-out`` section heading."""
    return bool(_FLOW_OUT_RE.search(body or ""))


def load_kind_sidecars_with_warnings(
    vault_root: str, kind: str
) -> tuple[dict[str, dict], list[tuple[str, str]]]:
    """Read every ``<vault_root>/<kind>/*.json`` sidecar → ``({stem: sidecar}, warnings)``.

    The single directory-scoped sidecar read in this codebase — sidecars, never
    the index, and never the ``.md`` body beside them, so every value returned
    is one atomically-written file's whole contents rather than a pair that a
    concurrent vault git-sync could tear apart.

    Nothing here raises. A missing kind directory contributes nothing at all
    (an absent kind is not a fault). Every other failure — an unlistable
    directory, an unreadable file, a file over :data:`_MAX_SIDECAR_BYTES`,
    JSON nested deep enough to exceed Python's recursion limit, invalid JSON,
    or JSON that is not an object — contributes one
    ``(vault_relative_path, message)`` warning and no entry, so a caller that
    wants to report the loss can, while a caller that only wants the nodes
    degrades to not seeing that one node. This is a walked read across every
    configured vault, potentially run by every teammate on content none of
    them authored, so a single hostile or corrupt file must cost only itself
    — never the read as a whole.

    A file that vanishes between the directory listing and the open (the torn
    read a vault git-sync pull produces) surfaces here as an unreadable-file
    warning, never as an exception out of the loop — one lost file never costs
    the directory its remaining records.

    An oversized file is caught on its ``stat`` alone, before any read: the
    size check is a prevention, not a recovery, so a multi-hundred-MB sidecar
    never enters memory in the first place. A file that stays under that
    ceiling but is pathologically *shaped* — JSON nested far deeper than any
    legitimate sidecar ever would be — is still read, and its parse is
    guarded against :class:`RecursionError` specifically: Python's recursive-
    descent JSON decoder walks one stack frame per nesting level, and that is
    the exception it raises when the interpreter's recursion limit is hit.
    :class:`MemoryError` is deliberately NOT caught alongside it — recovering
    from it is unsafe in general (the interpreter may already be too low on
    memory for the warning append or the next loop iteration to succeed), and
    the size ceiling above is what actually forecloses the memory-exhaustion
    vector, rather than a per-file catch racing the interpreter's own state.

    The dict-only filter is what makes the returned mapping type-safe for the
    graph algorithms: a sidecar holding a JSON array or scalar is reported and
    dropped rather than handed on as a graph node.
    """
    kind_dir = Path(vault_root) / kind
    warnings: list[tuple[str, str]] = []
    try:
        names = sorted(
            entry.name
            for entry in os.scandir(kind_dir)
            if entry.name.endswith(".json")
        )
    except (FileNotFoundError, NotADirectoryError):
        return {}, warnings
    except OSError as exc:
        warnings.append((f"{kind}/", f"cannot list directory: {exc}"))
        return {}, warnings

    sidecars: dict[str, dict] = {}
    for name in names:
        sidecar_path = kind_dir / name
        relative = f"{kind}/{name}"
        try:
            size = sidecar_path.stat().st_size
        except OSError as exc:
            warnings.append((relative, f"unreadable sidecar: {exc}"))
            continue
        if size > _MAX_SIDECAR_BYTES:
            warnings.append(
                (relative, f"sidecar too large ({size} bytes, max {_MAX_SIDECAR_BYTES})")
            )
            continue
        try:
            data = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except OSError as exc:
            warnings.append((relative, f"unreadable sidecar: {exc}"))
            continue
        except ValueError as exc:
            warnings.append((relative, f"invalid JSON: {exc}"))
            continue
        except RecursionError as exc:
            warnings.append((relative, f"sidecar JSON nested too deep: {exc}"))
            continue
        if not isinstance(data, dict):
            warnings.append((relative, "sidecar is not a JSON object"))
            continue
        sidecars[sidecar_path.stem] = data
    return sidecars, warnings


def _load_kind_sidecars(vault_root: str, kind: str) -> dict[str, dict]:
    """Read every ``<vault_root>/<kind>/*.json`` sidecar → ``{stem: sidecar}``.

    The warning-dropping view of :func:`load_kind_sidecars_with_warnings` both
    public loaders below are built from: a guard degrades to not seeing a
    malformed node rather than failing the whole write, and has no output
    channel to report the loss on.
    """
    return load_kind_sidecars_with_warnings(vault_root, kind)[0]


def load_task_sidecars(vault_root: str) -> dict[str, dict]:
    """Read every task sidecar under ``<vault_root>/task/`` → ``{name: sidecar}``.

    The source-of-truth read for the graph guards — sidecars, never the index.
    A malformed or unreadable sidecar is skipped (best-effort: the guard degrades
    to not seeing that node rather than failing the whole write).
    """
    return _load_kind_sidecars(vault_root, "task")


def load_design_sidecars(vault_root: str) -> dict[str, dict]:
    """Read every spec/adr sidecar under ``<vault_root>/{spec,adr}/`` →
    ``{"kind/name": sidecar}`` — the design-graph analogue of
    :func:`load_task_sidecars`.

    Directory-scoped the same way its task counterpart is: each of
    :data:`graph.DESIGN_KINDS` gets its own ``<vault_root>/<kind>/*.json`` glob,
    keyed by ``<kind>/<stem>`` so a ``spec/foo`` and an ``adr/foo`` never
    collide — the collision qualified-id keying exists to prevent. A missing
    ``spec/`` or ``adr/`` directory contributes nothing; a malformed or
    unreadable sidecar is skipped (best-effort, same as the task loader).
    """
    return {
        f"{kind}/{stem}": sidecar
        for kind in graph_mod.DESIGN_KINDS
        for stem, sidecar in _load_kind_sidecars(vault_root, kind).items()
    }


def confine_edge_reference(value: str, vault_root: str, kind: str = "task") -> str | None:
    """Return a guard-error string if *value* is an unsafe *kind* reference, else None.

    ``--parent``/``--depends-on`` values are record names, so they flow through the
    SAME name-resolution/confinement guard every RECORD_ID-bearing op uses
    (:func:`record_store.confine_record_id`): a ``..`` segment, absolute
    component, NUL byte, or empty/degenerate segment is rejected before the value
    is ever written. Existence is deliberately NOT checked — referential integrity
    is not enforced (a dangling edge is valid, per the record model's shape-only
    contract).

    *value* is a bare record NAME and *kind* is the record kind it is confined
    under — together they form the ``<kind>/<name>`` RECORD_ID handed to the
    store guard. **Security-relevant ordering contract:** a caller whose edge
    grammar qualifies the target itself (``kind/name[@stage]``) MUST split the
    entry and validate its kind BEFORE calling here, then pass the two halves
    separately. Confining a still-qualified, still-staged string would attribute
    every rejection to the raw entry, so a bad name would read as a kind or
    stage error and a rejection would not name the part that was actually
    unsafe. Both the message and the confined RECORD_ID name *kind*, so a
    rejection always identifies the surface the value was confined against.
    """
    if not value:
        return graph_mod.format_guard_message("edge-reference", f"empty {kind} reference")
    try:
        record_store_mod.confine_record_id(f"{kind}/{value}", vault_root)
    except record_store_mod.InvalidRecordIdError as exc:
        return graph_mod.format_guard_message(
            "edge-reference", f"unsafe {kind} reference {value!r}: {exc}"
        )
    return None


def load_scope_sidecars(vault_root: str) -> dict[str, dict]:
    """Read every spec and task sidecar → ``{"kind/name": sidecar}`` — the scope graph.

    The containment analogue of :func:`load_task_sidecars`: specs and tasks may
    parent each other, so the parent guards and the children listings read both
    kinds, keyed by qualified id so a ``spec/foo`` and a ``task/foo`` never
    collide. Best-effort the same way: a malformed sidecar is skipped.
    """
    return {
        f"{kind}/{stem}": sidecar
        for kind in sorted(graph_mod.SCOPE_KINDS)
        for stem, sidecar in _load_kind_sidecars(vault_root, kind).items()
    }


def evaluate_task_guards(
    *,
    kind: str,
    name: str,
    sidecar: dict,
    body: str,
    vault_root: str,
    status_set: str | None,
    deleting: bool = False,
    supplied_depends_on: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Evaluate the task ``depends-on`` guards for a create/update/delete.

    Returns ``(errors, notices)``:

      - ``errors`` block the operation (nothing is written): a ``depends-on``
        cycle or an unsafe or malformed ``depends-on`` reference. Each is a
        machine-parseable ``graph-guard [...]`` stderr line.
      - ``notices`` are non-blocking, printed only on a successful op: the
        dependent-warning (a depended-on task going ``dropped``/``superseded`` or
        being deleted).

    Containment (``parent``, ``child-order``, parent completion, the flow-out
    reminder) is judged by :func:`evaluate_scope_guards`, which spans specs too.

    *sidecar* is the MERGED record — what would land on disk. *supplied_depends_on*
    is the list of ``depends-on`` values this write newly supplies, and only
    those are judged by the edge-FORM check below. ``None`` (the default) means
    "every entry is newly supplied", which is what a create passes. Confinement is
    deliberately NOT narrowed: an unsafe reference is unsafe whoever wrote it.

    A no-op — ``([], [])`` — for every non-``task`` kind.
    """
    if kind != "task":
        return [], []

    # Delete only warns about dependents; it is never blocked.
    if deleting:
        graph = load_task_sidecars(vault_root)
        deps = graph_mod.dependents(graph, name)
        notices: list[str] = []
        if deps:
            notices.append(
                graph_mod.format_guard_message(
                    "dependents",
                    f"task {name!r} deleted but still depended on",
                    offenders=deps,
                )
            )
        return [], notices

    errors: list[str] = []

    # Edge references are confined before the graph is built — a malformed value
    # must never be written, and a traversal-shaped name must never reach disk.
    deps_field = sidecar.get("depends-on")
    deps = [d for d in deps_field if isinstance(d, str)] if isinstance(deps_field, list) else []
    for ref in deps:
        msg = confine_edge_reference(ref, vault_root)
        if msg:
            errors.append(msg)
    if errors:
        return errors, []

    # Task ``depends-on`` targets are BARE task names. The graph matches a stored
    # value byte-for-byte against a task's stem with no prefix normalization, so a
    # qualified or staged value writes clean and then reads as a detached node —
    # an edge the operator believes exists and that nothing ever traverses. It is
    # rejected here, after confinement, so a traversal-shaped value still reports
    # the containment breach it is.
    #
    # Scoped to what the write SUPPLIES, not to what the merged record holds: a
    # record stored before this check existed may carry a prefixed entry, and
    # judging those would block every later write to it — a plain ``--status``
    # flip included, stranding the record with no route to repair. Grandfathering
    # them keeps ``--unset-depends-on`` (the repair) available too, since a
    # removed entry is not in the merged list at all.
    form_checked = (
        deps if supplied_depends_on is None else [d for d in deps if d in supplied_depends_on]
    )
    for dep in form_checked:
        if "/" in dep or "@" in dep:
            errors.append(
                graph_mod.format_guard_message(
                    "task-edge-form",
                    f"depends-on entry {dep!r} must be a bare task name — "
                    f"'/' and '@' are not part of the task-edge grammar",
                )
            )
    if errors:
        return errors, []

    # The vault-wide sidecar load is deferred until a guard actually needs the
    # graph, and memoized so every guard below shares one load. A node with no
    # outgoing depends-on edges can never be the entry point of a NEW cycle.
    graph: dict[str, dict] | None = None

    def _graph() -> dict[str, dict]:
        nonlocal graph
        if graph is None:
            graph = load_task_sidecars(vault_root)
            graph[name] = sidecar
        return graph

    if deps:
        cycle = graph_mod.find_dependency_cycle(_graph(), start=name)
        if cycle:
            return [
                graph_mod.format_guard_message(
                    "depends-on-cycle",
                    f"task {name!r} would create a dependency cycle: "
                    + graph_mod.format_node_path(cycle),
                )
            ], []

    notices = []
    if status_set in ("dropped", "superseded"):
        dependents = graph_mod.dependents(_graph(), name)
        if dependents:
            notices.append(
                graph_mod.format_guard_message(
                    "dependents",
                    f"task {name!r} set to {status_set} but still depended on",
                    offenders=dependents,
                )
            )
    return errors, notices


#: The status that completes a parent, per scope kind.
_COMPLETING_STATUS: dict[str, str] = {"task": "done", "spec": "complete"}


def evaluate_scope_guards(
    *,
    kind: str,
    name: str,
    sidecar: dict,
    body: str,
    vault_root: str,
    status_set: str | None,
    deleting: bool = False,
    parent_supplied: bool = True,
    child_order_supplied: bool = True,
) -> tuple[list[str], list[str]]:
    """Evaluate the containment guards — ``parent`` and ``child-order`` — on a spec or task.

    Specs and tasks parent each other: a ``parent`` names ``spec/<name>`` or
    ``task/<name>`` in the record's own vault, or a bare ``<name>`` meaning
    ``task/<name>`` (the older form, which stored records keep). The graph read
    here is :func:`load_scope_sidecars`, keyed by qualified id, with the
    in-flight record overlaid.

    Blocking errors (nothing is written):

      - ``edge-reference``: the parent's name is unsafe (traversal, NUL, …).
        Judged on the merged record, supplied or not.
      - ``parent-form``: a supplied parent is not ``spec/…``, ``task/…`` or a
        bare name.
      - ``parent-missing``: a supplied parent is not a record in this vault —
        which is also how a parent that lives only in another vault is refused,
        since a parent is always resolved in the child's own vault.
      - ``parent-loop``: the record would become its own ancestor.
      - ``child-order``: a supplied ``child-order`` holds an entry that is not
        ``spec/…``/``task/…``, a repeat, or a record whose parent is not this
        one.
      - ``parent-completion``: a task set ``done`` or a spec set ``complete``
        while a child is unfinished (:data:`graph.FINISHED_STATUSES`).

    Notice (on success): the flow-out reminder, for a task with children set
    ``done`` without a ``## Flow-out`` section.

    *parent_supplied* / *child_order_supplied* say whether this write sets the
    field. Existence and form are judged only for a value the write supplies, so
    a record stored with a parent that later went missing stays updatable; and
    the order is judged only when supplied, so a child moving to another parent
    never blocks a later write to its old parent (its stale entry is ignored when
    the children are listed). A create passes the defaults, judging everything.

    A no-op — ``([], [])`` — for every kind outside :data:`graph.SCOPE_KINDS`,
    and on delete.
    """
    if kind not in graph_mod.SCOPE_KINDS or deleting:
        return [], []

    self_id = f"{kind}/{name}"
    errors: list[str] = []

    parent_raw = sidecar.get("parent")
    parent_id: str | None = None
    if isinstance(parent_raw, str):
        parent_id = graph_mod.parse_parent(parent_raw)
        if parent_id is not None:
            target_kind, _, target_name = parent_id.partition("/")
            msg = confine_edge_reference(target_name, vault_root, target_kind)
        elif "\0" in parent_raw or any(
            seg in ("", ".", "..") for seg in parent_raw.split("/")
        ):
            # Unreadable AND traversal-shaped: report the containment breach it
            # is, ahead of the form error below.
            msg = confine_edge_reference(parent_raw, vault_root) or (
                graph_mod.format_guard_message(
                    "edge-reference", f"unsafe parent reference {parent_raw!r}"
                )
            )
        else:
            msg = None
        if msg:
            return [msg], []
        if parent_supplied and parent_id is None:
            return [
                graph_mod.format_guard_message(
                    "parent-form",
                    f"parent {parent_raw!r} must name a spec or a task as "
                    f"spec/<name> or task/<name>",
                )
            ], []

    graph: dict[str, dict] | None = None

    def _graph() -> dict[str, dict]:
        nonlocal graph
        if graph is None:
            graph = load_scope_sidecars(vault_root)
            graph[self_id] = sidecar
        return graph

    if parent_id is not None:
        if parent_supplied and parent_id != self_id and parent_id not in _graph():
            return [
                graph_mod.format_guard_message(
                    "parent-missing",
                    f"parent {parent_raw!r} is not a record in this vault "
                    f"(a parent must be a spec or task in the child's own vault)",
                )
            ], []
        loop = graph_mod.find_ancestor_loop(_graph(), self_id)
        if loop:
            return [
                graph_mod.format_guard_message(
                    "parent-loop",
                    f"{kind} {name!r} would create a parent ancestor loop: "
                    + graph_mod.format_node_path(loop),
                )
            ], []

    order = sidecar.get("child-order")
    if child_order_supplied and isinstance(order, list) and order:
        kids = set(graph_mod.children(_graph(), self_id))
        seen: set[str] = set()
        for entry in order:
            if not isinstance(entry, str) or graph_mod.parse_parent(entry) != entry:
                errors.append(
                    graph_mod.format_guard_message(
                        "child-order",
                        f"child-order entry {entry!r} must name a spec or a task as "
                        f"spec/<name> or task/<name>",
                    )
                )
            elif entry in seen:
                errors.append(
                    graph_mod.format_guard_message(
                        "child-order", f"child-order names {entry!r} more than once"
                    )
                )
            elif entry not in kids:
                errors.append(
                    graph_mod.format_guard_message(
                        "child-order",
                        f"child-order entry {entry!r} is not a child of {self_id!r}",
                    )
                )
            if isinstance(entry, str):
                seen.add(entry)
        if errors:
            return errors, []

    if status_set is not None and status_set == _COMPLETING_STATUS[kind]:
        open_children = graph_mod.non_terminal_children(_graph(), self_id)
        if open_children:
            return [
                graph_mod.format_guard_message(
                    "parent-completion",
                    f"cannot set {kind} {name!r} to {status_set} — unfinished children remain",
                    offenders=open_children,
                )
            ], []

    notices: list[str] = []
    if (
        kind == "task"
        and status_set == "done"
        and graph_mod.children(_graph(), self_id)
        and not body_has_flow_out(body)
    ):
        notices.append(
            graph_mod.format_guard_message(
                "flow-out",
                f"task {name!r} completed without a '## Flow-out' section — "
                f"capture the knowledge flow-out",
            )
        )
    return errors, notices


#: The design kinds spelled as a sorted list, for error messages (computed once).
_DESIGN_KIND_LIST: list[str] = sorted(graph_mod.DESIGN_KINDS)


def _design_parse_error(entry: object, parsed: graph_mod.ParsedDependency) -> str:
    """Render one rejected ``depends-on`` entry as a blocking guard message.

    Branches on the closed set of ``error`` codes :func:`graph.parse_dependency`
    returns — the codes are part of ``ParsedDependency.error``'s contract, so
    every one of them gets its own named guard line rather than a shared
    "malformed entry". Grammar rejections carry the ``design-edge-form`` tag,
    stage-vocabulary rejections ``design-edge-stage``; a stage rejection always
    spells out the *target* kind's usable stages, not just the violation.
    """
    if parsed.error == graph_mod.ERR_NO_KIND:
        return graph_mod.format_guard_message(
            "design-edge-form",
            f"depends-on entry {entry!r} must be a qualified target "
            f"'<kind>/<name>[@<stage>]' with kind one of {_DESIGN_KIND_LIST}",
        )
    if parsed.error == graph_mod.ERR_TASK_KIND:
        return graph_mod.format_guard_message(
            "design-edge-form",
            f"depends-on entry {entry!r} targets a task — a design dependency "
            f"may only target {_DESIGN_KIND_LIST}",
        )
    if parsed.error == graph_mod.ERR_UNKNOWN_KIND:
        return graph_mod.format_guard_message(
            "design-edge-form",
            f"depends-on entry {entry!r} names unknown dependency kind "
            f"{parsed.kind!r} — must be one of {_DESIGN_KIND_LIST}",
        )
    stages = list(graph_mod.SUCCESS_CHAINS[parsed.kind])
    if parsed.error == graph_mod.ERR_UNKNOWN_STAGE:
        return graph_mod.format_guard_message(
            "design-edge-stage",
            f"depends-on entry {entry!r} names stage {parsed.stage!r}, which is not "
            f"a status of kind {parsed.kind!r} — valid {parsed.kind} stages: {stages}",
        )
    return graph_mod.format_guard_message(
        "design-edge-stage",
        f"depends-on entry {entry!r} requires stage {parsed.stage!r}, which means the "
        f"target failed — valid {parsed.kind} stages: {stages}",
    )


def _design_edge_error(entry: object, vault_root: str) -> str | None:
    """Return a blocking guard message for *entry*, or ``None`` if it is safe.

    The ordering is the whole point: :func:`graph.parse_dependency` splits the
    ``@stage`` tail off and validates the kind FIRST, and only the surviving
    bare name is confined — under the entry's own kind, not a hardcoded one. An
    entry whose name is traversal-shaped therefore reports a confinement breach
    against that name, never a kind or stage error that would point the operator
    at the wrong half of the value.

    The one-level check runs LAST, after confinement, for the same reason: a
    name is split off the FIRST ``/``, so a nested name and a traversal both
    carry a second slash, and a traversal must keep reporting the containment
    breach it actually is. A name that survives confinement and still carries a
    ``/`` is rejected here — the documented grammar is ``kind/name[@stage]``,
    one level, and :func:`load_design_sidecars` globs one level, so a nested
    name resolves to no sidecar that can ever exist: not a dangling edge (which
    is valid) but a permanently unresolvable one.
    """
    parsed = graph_mod.parse_dependency(entry)
    if parsed.error is not None:
        return _design_parse_error(entry, parsed)
    msg = confine_edge_reference(parsed.name, vault_root, kind=parsed.kind)
    if msg is not None:
        return msg
    if "/" in parsed.name:
        return graph_mod.format_guard_message(
            "design-edge-form",
            f"depends-on entry {entry!r} names {parsed.name!r} — a dependency name is "
            f"one path segment, so '<kind>/<name>[@<stage>]' carries exactly one '/'",
        )
    return None


#: Wikilink pattern matching one renamed record's stem, independent of
#: :func:`record.rename.rewrite_body`'s own copy. See
#: :func:`compute_stem_rewrite` for why this is a deliberate duplication.
def _stem_wikilink_pattern(kind: str, old_stem: str) -> re.Pattern:
    return re.compile(
        r"\[\[(" + re.escape(kind) + r"/)?" + re.escape(old_stem) + r"(\|[^\]\n]*)?\]\]"
    )


def compute_stem_rewrite(body: str, kind: str, old_stem: str, new_stem: str) -> str:
    """Rewrite every exact-stem wikilink to *old_stem*, and nothing else.

    This is a deliberately independent reimplementation of
    :func:`record.rename.rewrite_body` — the guard that keys a rename's
    ``active``-adr exemption on this function must not trust the SAME
    computation the rename sweep already performed, or a bug (or an accidental
    widening) in that one copy would silently widen the exemption too. Two
    independent implementations of "pure stem substitution" must agree before
    a rename-path body change against an ``active`` adr is allowed to land.
    """
    return _stem_wikilink_pattern(kind, old_stem).sub(
        lambda m: f"[[{m.group(1) or ''}{new_stem}{m.group(2) or ''}]]", body
    )


#: Per kind, the statuses under which the authored body is frozen. ``draft`` is
#: the only editable status an adr or spec can hold; every other status is
#: reachable only by activating the record or by an exit from it, so the whole
#: set carries a decision that has been committed. Freezing the exits, not just
#: the first frozen status, is what makes the freeze hold: enforcement keyed on
#: ``active`` alone is defeated by first moving the record out of ``active`` and
#: then editing it under the unenforced status. A decision has no editable
#: status, so every status in its vocabulary is frozen. A kind absent from the
#: table is never frozen.
FROZEN_STATUSES: dict[str, frozenset[str]] = {
    "adr": frozenset({"active", "superseded", "dropped"}),
    "spec": frozenset({"ready", "planned", "complete", "superseded", "dropped"}),
    "decision": frozenset(record_model.STATUS_VOCAB["decision"]),
    "task": frozenset({"done", "dropped", "superseded"}),
}

#: Kinds whose frozen statuses cannot be left for ``draft``. A task may be
#: reopened; a decision has no ``draft`` to return to.
_NO_RETURN_TO_DRAFT: frozenset[str] = frozenset({"adr", "spec"})


def _supersede_command(kind: str, name: str, successor: str = "<successor-id>") -> str:
    """The runnable ``lore record supersede`` template with *kind*/*name* as the predecessor.

    A record id whose characters a shell would reinterpret is never printed
    inside a command: the template carries a placeholder and the reader must
    quote the id by hand.
    """
    record_id = f"{kind}/{name}"
    shown = record_id if _SHELL_SAFE_ID_RE.fullmatch(record_id) else _UNSAFE_ID_PLACEHOLDER
    return f"lore record supersede {shown} --by {successor}"


def _dropped_remedy(kind: str) -> str:
    """What to do about a ``dropped`` record: the supersede verb refuses it.

    A dropped record was abandoned, so ``lore record supersede`` will not name
    it as a predecessor (``[supersede-dropped-predecessor]``); the work, if it
    is wanted again, is a new record.
    """
    return f"A dropped {kind} has no successor; write a new {kind} instead."


_DIFF_LINE_LIMIT = 80


_SHELL_SAFE_ID_RE = re.compile(r"[A-Za-z0-9._/-]+")

_UNSAFE_ID_PLACEHOLDER = "<record-id: not shell-safe, quote the id by hand>"


def _is_frozen(kind: str, prior_status: str | None) -> bool:
    return prior_status in FROZEN_STATUSES.get(kind, frozenset())


def _first_differing_line(prior: str, new: str) -> str:
    """Name the first authored-content line where *new* departs from *prior*.

    Lines are split on the CommonMark boundaries :mod:`sections` uses, with
    their terminators kept, so a change confined to a line ending is named as
    such rather than skipped.
    """
    prior_lines = sections_mod._split_lines(prior)
    new_lines = sections_mod._split_lines(new)
    for n, (old_line, new_line) in enumerate(zip(prior_lines, new_lines), start=1):
        if old_line == new_line:
            continue
        old_text = sections_mod._content(old_line)
        new_text = sections_mod._content(new_line)
        if old_text == new_text:
            return f"authored-content line {n} differs only in its line terminator"
        return f"authored-content line {n} is now {_clip(new_text)}"
    n = min(len(prior_lines), len(new_lines)) + 1
    if len(new_lines) > len(prior_lines):
        return f"authored-content line {n} was added: {_clip(sections_mod._content(new_lines[n - 1]))}"
    return f"authored-content line {n} was removed: {_clip(sections_mod._content(prior_lines[n - 1]))}"


def _clip(line: str) -> str:
    shown = line if len(line) <= _DIFF_LINE_LIMIT else line[:_DIFF_LINE_LIMIT] + "..."
    return repr(shown)


def check_frozen_status(
    *,
    kind: str,
    name: str,
    prior_status: str | None,
    status_set: str | None,
) -> str | None:
    """Block an ``adr`` or ``spec`` in a frozen status being flipped back to ``draft``.

    Freezing the body under every frozen status is not sufficient on its own:
    ``draft`` is editable by design, so a write that returns a frozen record to
    ``draft`` would launder the enforcement away and re-open the body to the
    very next write. Blocking that one transition closes the set. A task may
    leave ``done`` / ``dropped`` / ``superseded`` for any status, and a decision
    has no ``draft`` to return to, so neither is checked.

    Every other transition stays open — ``active`` -> ``superseded`` / ``dropped``
    is the supersession flow, and the target status has no bearing on the body
    freeze, which is keyed on the PRIOR status alone.
    """
    if kind not in _NO_RETURN_TO_DRAFT:
        return None
    if not _is_frozen(kind, prior_status):
        return None
    if status_set != "draft":
        return None
    node = graph_mod.format_node(f"{kind}/{name}")
    if prior_status == "dropped":
        tail = _dropped_remedy(kind)
    else:
        tail = (
            "Write a new adr and supersede this one instead: "
            if kind == "adr"
            else "A change of scope is a supersession: "
        ) + f"`{_supersede_command(kind, name)}`."
    return graph_mod.format_guard_message(
        "frozen-status",
        f"{node} is {prior_status} — a {kind} cannot return to draft. Its body "
        f"is frozen and reopening the record would lift that. {tail}",
    )


def check_frozen_body(
    *,
    kind: str,
    name: str,
    prior_status: str | None,
    prior_body: str | None,
    new_body: str,
    allowed_body: str | None = None,
) -> str | None:
    """Block a write that changes the authored content of a frozen record.

    The frozen statuses are per kind (:data:`FROZEN_STATUSES`), judged on the
    record's PRIOR on-disk status — never the status this write applies, so a
    status-only write passes this check and a body change riding the same write
    is refused. (A flip into ``superseded`` is refused by
    :func:`check_superseded_status`, not here.) Authored content is the body minus
    the kind's pipeline-maintained sections (:func:`sections.authored_content`),
    so a change confined to a spec's ``## Follow-ups`` passes a plain update.

    Returns a formatted ``graph-guard`` message, or ``None`` when the write may
    proceed. A ``None`` *prior_body* is the no-enforcement default: the caller is
    a seam with nothing prior to compare against (a fresh create, or a seam that
    has not been taught to thread its prior body in).

    Both bodies go through :func:`store.neutralize_fences` before comparison —
    the normalization every write applies before anything reaches disk — so the
    comparison judges exactly what will land. The section strip runs after it.

    *allowed_body*, when given, is a second value the normalized *new_body* may
    match instead of the prior content. The caller must derive it independently:
    ``lore record amend`` passes its own resolved new body (the one write allowed
    to change a frozen body, because it records the change in the record's
    ``change-history``), and the rename sweep passes a pure stem substitution
    (see :func:`compute_stem_rewrite`). Only this check reads it.

    This reads the prior status and the two bodies only; it never loads the
    vault graph.
    """
    if not _is_frozen(kind, prior_status):
        return None
    if prior_body is None:
        return None
    new_norm = record_store_mod.neutralize_fences(new_body)
    prior_norm = record_store_mod.neutralize_fences(prior_body)
    if new_norm == prior_norm:
        return None
    if allowed_body is not None and new_norm == record_store_mod.neutralize_fences(allowed_body):
        return None
    prior_authored = sections_mod.authored_content(kind, prior_norm)
    new_authored = sections_mod.authored_content(kind, new_norm)
    if prior_authored == new_authored:
        return None
    node = graph_mod.format_node(f"{kind}/{name}")
    plain_update_sections = " or ".join(
        section.heading for section in sections_mod.PIPELINE_SECTIONS.get(kind, ())
    )
    sections_clause = (
        f"A plain update may change only {plain_update_sections}."
        if plain_update_sections
        else "No section passes a plain update."
    )
    if prior_status == "dropped":
        scope_clause = _dropped_remedy(kind)
    elif kind == "adr":
        scope_clause = (
            "For a material change, supersede it: write the successor, then run "
            f"`{_supersede_command(kind, name, 'adr/<successor>')}`."
        )
    else:
        scope_clause = (
            f"A change of scope is a supersession: `{_supersede_command(kind, name)}`."
        )
    shell_safe = _SHELL_SAFE_ID_RE.fullmatch(f"{kind}/{name}") is not None
    if shell_safe:
        amend_clause = (
            f"To correct the body in place, run `lore record amend {node} "
            '--reason "<why>" --initiated-by agent|operator --base <revision>` with '
            "the corrected body on stdin (<revision> is in `lore record show "
            f"{node}`; pass --diff with a unified diff instead of --base); the "
            "reason and the diff are kept in the record's change-history."
        )
    else:
        amend_clause = (
            "To correct the body in place, use `lore record amend` with a reason, "
            "the corrected body on stdin, and --base <revision> (or --diff with a "
            "unified diff); the reason and the diff are kept in the record's "
            "change-history. This record's id is not shell-safe, so no command is "
            "printed for it: quote the id by hand."
        )
    reopen_clause = (
        f" Reopening the task with a status-only update (`lore record update {node} "
        "--status <status>`, no stdin) is the other route."
        if kind == "task" and shell_safe
        else ""
    )
    return graph_mod.format_guard_message(
        "frozen-body",
        f"{node} is a {kind} at {prior_status} — its authored content is frozen "
        f"({_first_differing_line(prior_authored, new_authored)}). "
        f"Do not edit it directly. {sections_clause} {scope_clause} "
        f"{amend_clause} An agent "
        "always passes `--initiated-by agent`; `operator` is for an edit a human "
        f"instructed, and is an audit label, not a permission check.{reopen_clause}",
    )


def check_frozen_record(
    *,
    kind: str,
    name: str,
    prior_status: str | None,
    prior_body: str | None,
    new_body: str,
    status_set: str | None,
    allowed_body: str | None = None,
) -> str | None:
    """The freeze for every kind: the status check, then the body check."""
    return check_frozen_status(
        kind=kind, name=name, prior_status=prior_status, status_set=status_set
    ) or check_frozen_body(
        kind=kind,
        name=name,
        prior_status=prior_status,
        prior_body=prior_body,
        new_body=new_body,
        allowed_body=allowed_body,
    )


def refuses_superseded_write(
    status_set: str | None,
    prior_status: str | None,
    resulting_status: str | None = None,
) -> bool:
    """Whether a create/update write into ``superseded`` must be refused.

    ``superseded`` is reached only through ``lore record supersede``, which
    records the successor's edge alongside the flip. A write is refused when it
    asks for the status (*status_set* is ``superseded``) — which is also how a
    create is judged, it having no prior — or when the record is known to have
    been something else and would end up ``superseded`` (*resulting_status*
    against a *prior_status* that is neither ``superseded`` nor unknown).

    A record that is already ``superseded`` and receives an unrelated write (a
    label, an amend) is not asking for the status, and a caller with no prior
    status to read — a conflict-settle judging a merged record — cannot say the
    record moved at all; both are left alone, which is why the resulting status
    alone is never the test.

    Pure: the guard in :func:`evaluate_graph_guards` and any caller that must
    predict the guard's verdict from a parsed command line both call this.
    """
    if status_set == "superseded":
        return True
    return (
        resulting_status == "superseded"
        and prior_status is not None
        and prior_status != "superseded"
    )


def check_superseded_status(
    *,
    kind: str,
    name: str,
    prior_status: str | None,
    status_set: str | None,
    resulting_status: str | None,
) -> str | None:
    """Refuse a create/update write into ``superseded`` and print the verb to use."""
    if not refuses_superseded_write(status_set, prior_status, resulting_status):
        return None
    node = graph_mod.format_node(f"{kind}/{name}")
    record_id = f"{kind}/{name}"
    shown = record_id if _SHELL_SAFE_ID_RE.fullmatch(record_id) else _UNSAFE_ID_PLACEHOLDER
    return graph_mod.format_guard_message(
        "superseded-status",
        f"{node} cannot be set to superseded by create or update — a supersession "
        f"is recorded in one step with `{_supersede_command(kind, name)}`, which "
        "writes the supersedes edge on the successor (the edge lands on the "
        "successor, not on this record) and flips this record's status together. "
        f"To undo a supersession made by mistake: `lore record update {shown} "
        "--status <prior status>`, then `lore record update <successor-id> "
        f"--unset-supersedes {shown}`.",
    )


def _split_supersedes_entry(entry: object) -> tuple[str, str] | None:
    """Split one ``supersedes`` entry into ``(kind, name)``; ``None`` when malformed.

    Format is ``<kind>/<name>`` — a first-``/`` split, same shape as a design
    ``depends-on`` entry but with no ``@stage`` tail. An empty kind or empty
    name (including a bare string with no ``/`` at all) is malformed.
    """
    if not isinstance(entry, str) or "/" not in entry:
        return None
    kind_part, _, name_part = entry.partition("/")
    if not kind_part or not name_part:
        return None
    return kind_part, name_part


def evaluate_supersedes_guard(*, kind: str, name: str, sidecar: dict, vault_root: str) -> list[str]:
    """Validate the ``supersedes`` edge: format and self-edge only, no cycle check.

    Unlike ``depends-on``, ``supersedes`` carries no runnability semantics to
    protect, so this is intentionally a shallow guard: each entry must split
    into a non-empty ``kind/name`` whose kind segment is one of the closed
    record kinds (the same vocabulary ``related`` validates against in
    ``record.model._check_related``), and must not name the record's own
    ``kind/name``. The kind check stops a traversal sequence in the *kind*
    segment (``../../etc/passwd``, which first-``/``-splits into kind ``..``)
    from being written verbatim: this value is later resolved to a filesystem
    path by a downstream consumer, and the vault is a shared, syncing artifact,
    so this is defense in depth rather than reliance on that consumer's own
    path-safety check alone. The name segment is then confined through
    :func:`confine_edge_reference`, the same helper ``--parent`` and
    ``--depends-on`` already use, so ``adr/../../x`` is rejected as the
    containment breach it is rather than written and left to that consumer. A mutual pair (``A`` supersedes ``B``, then
    separately ``B`` supersedes ``A``) is deliberately NOT rejected here — each
    write is judged on its own, so the chain reaches a downstream reader that
    owns the multi-hop cycle guard. Ungated: this runs for every kind, not
    routed through the task/design dispatch below.
    """
    errors: list[str] = []
    entries = sidecar.get("supersedes")
    if not isinstance(entries, list):
        return errors
    for entry in entries:
        split = _split_supersedes_entry(entry)
        if split is None:
            errors.append(
                graph_mod.format_guard_message(
                    "supersedes-reference",
                    f"malformed supersedes entry {entry!r}: must be KIND/NAME with a"
                    " non-empty kind and name",
                )
            )
            continue
        entry_kind, entry_name = split
        if not record_model.is_valid_kind(entry_kind):
            errors.append(
                graph_mod.format_guard_message(
                    "supersedes-reference",
                    f"malformed supersedes entry {entry!r}: {entry_kind!r} is not a"
                    " valid kind",
                )
            )
            continue
        # Confine the NAME segment against the same surface `--parent` and
        # `--depends-on` are confined against. The kind check above satisfies
        # confine_edge_reference's ordering contract: the entry is split and
        # its kind validated before the name half is confined, so a rejection
        # names the part that was actually unsafe.
        msg = confine_edge_reference(entry_name, vault_root, kind=entry_kind)
        if msg is not None:
            errors.append(msg)
            continue
        if entry_kind == kind and entry_name == name:
            errors.append(
                graph_mod.format_guard_message(
                    "supersedes-self-edge",
                    f"{graph_mod.format_node(f'{kind}/{name}')} cannot supersede itself",
                )
            )
    return errors


#: Kinds whose supersession must name a record that is itself committed: an
#: adr, spec or decision retired in favour of a draft would leave nothing
#: authoritative in its place. A task carries no such commitment.
_FROZEN_PREDECESSOR_KINDS: frozenset[str] = frozenset({"adr", "spec", "decision"})

#: Upper bound on records visited while walking ``supersedes`` edges for a
#: cycle, so a malformed or enormous chain cannot make the verb run unbounded.
_SUPERSEDE_CHAIN_LIMIT = 256

#: Upper bound on ``supersedes`` entries examined in all, whatever they hold, so a
#: sidecar padded with non-string or repeated entries cannot make the walk run
#: unbounded either.
_SUPERSEDE_ENTRY_LIMIT = 4096


def _supersede_refusal(guard: str, message: str) -> list[str]:
    return [graph_mod.format_guard_message(guard, message)]


def _supersedes_reaches(
    start: dict, target_id: str, load_sidecar: Callable[[str], dict | None]
) -> bool | None:
    """Whether following ``supersedes`` edges from *start* arrives at *target_id*.

    Breadth-first over resolved records, visiting each at most once; an entry
    that does not resolve ends that branch. Returns ``None`` when the walk would
    pass :data:`_SUPERSEDE_CHAIN_LIMIT` records or examine more than
    :data:`_SUPERSEDE_ENTRY_LIMIT` entries, so the caller can refuse rather than
    take an unfinished walk for an answer.
    """
    queue = deque(start.get("supersedes") or [])
    seen: set[str] = set()
    examined = 0
    while queue:
        if examined >= _SUPERSEDE_ENTRY_LIMIT or len(seen) >= _SUPERSEDE_CHAIN_LIMIT:
            return None
        examined += 1
        entry = queue.popleft()
        if not isinstance(entry, str) or entry in seen:
            continue
        if entry == target_id:
            return True
        seen.add(entry)
        sidecar = load_sidecar(entry)
        if sidecar:
            queue.extend(sidecar.get("supersedes") or [])
    return False


def evaluate_supersede_pairing(
    *,
    predecessor_id: str,
    predecessor: dict,
    successor_id: str,
    successor: dict,
    load_sidecar: Callable[[str], dict | None],
) -> list[str]:
    """Judge whether *successor* may be recorded as superseding *predecessor*.

    Returns the first applicable refusal as a one-element list of
    ``graph-guard [supersede-...]`` lines, or ``[]`` when the pair is fine.
    The checks run in a fixed order so a pair that breaks several rules is
    reported by the most basic one: same record, a predecessor kind with no
    ``superseded`` status, a ``dropped`` predecessor, a ``superseded`` or
    ``dropped`` successor, a cycle through ``supersedes`` edges, and finally the
    frozen pairing (an adr, spec or decision predecessor needs a successor in a
    frozen status; a task predecessor takes any live successor).

    *load_sidecar* resolves a ``kind/name`` to its sidecar (``None`` when it does
    not resolve); only the cycle walk uses it. Each edge is ``kind/name`` with no
    vault, so a pair may span vaults.
    """
    pred_kind = predecessor_id.partition("/")[0]
    succ_kind = successor_id.partition("/")[0]
    pred_node = graph_mod.format_node(predecessor_id)
    succ_node = graph_mod.format_node(successor_id)
    if predecessor_id == successor_id:
        return _supersede_refusal(
            "supersede-self", f"{pred_node} cannot be superseded by itself"
        )
    if "superseded" not in record_model.STATUS_VOCAB.get(pred_kind, ()):
        return _supersede_refusal(
            "supersede-no-superseded-status",
            f"a {pred_kind} has no superseded status, so {pred_node} cannot be superseded",
        )
    if predecessor.get("status") == "dropped":
        return _supersede_refusal(
            "supersede-dropped-predecessor",
            f"{pred_node} is dropped — a dropped record has no successor to name",
        )
    if successor.get("status") in ("superseded", "dropped"):
        return _supersede_refusal(
            "supersede-dead-successor",
            f"{succ_node} is {successor.get('status')} and cannot replace {pred_node}",
        )
    reaches = _supersedes_reaches(predecessor, successor_id, load_sidecar)
    if reaches is None:
        return _supersede_refusal(
            "supersede-chain-too-long",
            f"{pred_node} has a supersedes chain too long to check for a cycle, so"
            f" {succ_node} cannot be recorded as its successor",
        )
    if reaches:
        return _supersede_refusal(
            "supersede-cycle",
            f"{pred_node} already supersedes {succ_node}, directly or through a chain of"
            " supersedes edges — recording the reverse would make a cycle",
        )
    if pred_kind in _FROZEN_PREDECESSOR_KINDS and successor.get("status") not in (
        FROZEN_STATUSES.get(succ_kind, frozenset())
    ):
        return _supersede_refusal(
            "supersede-unfrozen-successor",
            f"{pred_node} is a {pred_kind}; its successor {succ_node} is "
            f"{successor.get('status')!r}, not a frozen status — settle the successor first",
        )
    return []


def evaluate_design_guards(
    *,
    kind: str,
    name: str,
    sidecar: dict,
    vault_root: str,
    status_set: str | None,
    deleting: bool = False,
) -> tuple[list[str], list[str]]:
    """Evaluate the design graph guards for a spec/adr create/update/delete.

    Returns ``(errors, notices)`` in the same shape :func:`evaluate_task_guards`
    does, and is likewise a no-op — ``([], [])`` — for every kind outside
    :data:`graph.DESIGN_KINDS`:

      - ``errors`` block the operation (nothing is written): every
        ``depends-on`` entry that fails the ``kind/name[@stage]`` grammar
        (a name carrying its own ``/`` included — the grammar is one level) or
        the target kind's stage vocabulary, an entry whose name breaks vault
        confinement, and a stage-blind dependency cycle over the qualified-id
        design graph.
      - ``notices`` are non-blocking, printed only on a successful op: the
        dependent warning raised when this record flips to a failure status or is
        deleted while other design records still depend on it.

    Existence is deliberately NOT checked: a dependency on a record that does not
    exist yet is a valid write (the record model's shape-only contract), so only
    a cycle — a statement about edges that DO resolve — can block.

    Tags are namespaced against their task-graph counterparts
    (``design-depends-on-cycle`` vs ``depends-on-cycle``, ``design-dependents``
    vs ``dependents``) so the bracketed tag alone identifies which graph rejected
    a write. The confinement guard keeps the shared ``edge-reference`` tag: it is
    one guard with one meaning on both graphs, and its message names the kind it
    confined under.
    """
    if kind not in graph_mod.DESIGN_KINDS:
        return [], []

    qualified_id = f"{kind}/{name}"

    # Delete only warns about dependents; it is never blocked.
    if deleting:
        deps = graph_mod.design_dependents(load_design_sidecars(vault_root), qualified_id)
        notices: list[str] = []
        if deps:
            notices.append(
                graph_mod.format_guard_message(
                    "design-dependents",
                    f"{graph_mod.format_node(qualified_id)} deleted but still depended on",
                    offenders=deps,
                )
            )
        return [], notices

    errors: list[str] = []

    # Every entry is parsed, kind-validated and confined before the graph is
    # built — a malformed or traversal-shaped value must never reach disk, and
    # the vault-wide load must not be paid for a write that is already rejected.
    entries_field = sidecar.get("depends-on")
    entries = entries_field if isinstance(entries_field, list) else []
    for entry in entries:
        msg = _design_edge_error(entry, vault_root)
        if msg:
            errors.append(msg)
    if errors:
        return errors, []

    # Same lazy load as the task guards: a record with no outgoing edges can
    # never be the entry point of a NEW cycle, so a plain status update that is
    # not a failure transition never touches the vault-wide glob+parse.
    design_graph: dict[str, dict] | None = None

    def _graph() -> dict[str, dict]:
        nonlocal design_graph
        if design_graph is None:
            design_graph = load_design_sidecars(vault_root)
            design_graph[qualified_id] = sidecar
        return design_graph

    if entries:
        cycle = graph_mod.find_design_dependency_cycle(_graph(), start=qualified_id)
        if cycle:
            errors.append(
                graph_mod.format_guard_message(
                    "design-depends-on-cycle",
                    f"{graph_mod.format_node(qualified_id)} would create a dependency cycle: "
                    + graph_mod.format_node_path(cycle),
                )
            )
    if errors:
        return errors, []

    notices = []
    if status_set in graph_mod.FAILURE_STATUSES:
        deps = graph_mod.design_dependents(_graph(), qualified_id)
        if deps:
            notices.append(
                graph_mod.format_guard_message(
                    "design-dependents",
                    f"{graph_mod.format_node(qualified_id)} set to {status_set} "
                    f"but still depended on",
                    offenders=deps,
                )
            )
    return errors, notices


def evaluate_graph_guards(
    *,
    kind: str,
    name: str,
    sidecar: dict,
    body: str,
    vault_root: str,
    status_set: str | None,
    deleting: bool = False,
    supplied_depends_on: list[str] | None = None,
    parent_supplied: bool = True,
    child_order_supplied: bool = True,
    prior_body: str | None = None,
    prior_status: str | None = None,
    allowed_body: str | None = None,
    allow_superseded_status: bool = False,
) -> tuple[list[str], list[str]]:
    """Route a create/update/delete to the graph guards for its *kind*.

    The freeze (:func:`check_frozen_record`) runs first, for every kind, ahead of
    the kind-specific policy: a refused write never pays for a graph load.

    One signature for every caller: ``task`` goes to :func:`evaluate_task_guards`,
    a design kind to :func:`evaluate_design_guards`, and any other kind is the
    same ``([], [])`` no-op both of those return on their own — no kind carries
    two dependency graphs, so exactly one of those policies runs. Containment is
    judged beside it by :func:`evaluate_scope_guards` for specs and tasks.
    ``body`` is consumed by the flow-out ritual reminder and by the freeze
    check. *supplied_depends_on* is task-only: the task-edge form check
    grandfathers already-stored edges, because its rule postdates the data it
    reads. Every design ``depends-on`` entry on disk was written under the
    design grammar, so that policy judges the merged record whole.
    *parent_supplied* / *child_order_supplied* go to the containment guards (see
    :func:`evaluate_scope_guards`).

    *prior_body* / *prior_status* are the record's on-disk values BEFORE this
    write — consumed only by the freeze check, and both default to ``None``: a
    caller that has not been taught to thread them in (a fresh create, or a
    seam with no natural "prior" to read) gets no enforcement, never a false
    rejection, on that seam. See :func:`check_frozen_body`.

    *allowed_body* is the one body a frozen record may change to (the amend
    verb's own resolved new body); it is forwarded to that check and to nothing
    else, so every other guard runs unchanged.

    *allow_superseded_status* lifts the ``superseded-status`` refusal
    (:func:`check_superseded_status`) and nothing else. Only the supersede verb
    passes it, from Python; no command-line flag, environment variable or
    config key reaches it, so create and update can never set ``superseded``.
    """
    supersedes_errors = evaluate_supersedes_guard(
        kind=kind, name=name, sidecar=sidecar, vault_root=vault_root
    )
    if not deleting:
        if not allow_superseded_status:
            superseded_msg = check_superseded_status(
                kind=kind,
                name=name,
                prior_status=prior_status,
                status_set=status_set,
                resulting_status=sidecar.get("status"),
            )
            if superseded_msg:
                return supersedes_errors + [superseded_msg], []
        frozen_msg = check_frozen_record(
            kind=kind,
            name=name,
            prior_status=prior_status,
            prior_body=prior_body,
            new_body=body,
            status_set=status_set,
            allowed_body=allowed_body,
        )
        if frozen_msg:
            return supersedes_errors + [frozen_msg], []
    if kind == "task":
        errors, notices = evaluate_task_guards(
            kind=kind,
            name=name,
            sidecar=sidecar,
            body=body,
            vault_root=vault_root,
            status_set=status_set,
            deleting=deleting,
            supplied_depends_on=supplied_depends_on,
        )
    elif kind in graph_mod.DESIGN_KINDS:
        errors, notices = evaluate_design_guards(
            kind=kind,
            name=name,
            sidecar=sidecar,
            vault_root=vault_root,
            status_set=status_set,
            deleting=deleting,
        )
    else:
        errors, notices = [], []
    scope_errors, scope_notices = evaluate_scope_guards(
        kind=kind,
        name=name,
        sidecar=sidecar,
        body=body,
        vault_root=vault_root,
        status_set=status_set,
        deleting=deleting,
        parent_supplied=parent_supplied,
        child_order_supplied=child_order_supplied,
    )
    if errors or scope_errors:
        return supersedes_errors + errors + scope_errors, []
    return supersedes_errors, notices + scope_notices
