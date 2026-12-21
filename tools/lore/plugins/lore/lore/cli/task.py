"""``lore task`` — read-only task-graph views over specs and tasks.

A thin renderer over ``record/graph.py`` (the pure edge-map/query module) and
``record/guards.py``'s task-sidecar loader + ``cli/record.py``'s multi-vault
record locator — this module reuses all three rather than re-deriving graph
traversal or vault resolution. It never writes; it is the read counterpart to
the ``--parent``/``--child-order``/``--depends-on`` write-time guards in
``record/guards.py``. Containment spans specs and tasks; ``depends-on`` and
the runnable marker are task-only.
"""
from __future__ import annotations

import sys

from ..record import guards as guards_mod
from .record import _find_current_record_location, _resolve_named_vault


def _display(qualified_id: str) -> str:
    """A node as ``lore task graph`` prints it: a task by bare name, a spec as ``spec/NAME``."""
    kind, _, name = qualified_id.partition("/")
    return name if kind == "task" else qualified_id


def _render_task_graph(scope_graph: dict, task_graph: dict, root: str) -> str:
    """Render the containment subtree rooted at *root* as indented plain text.

    *scope_graph* is the vault's specs and tasks keyed by qualified id
    (:func:`guards.load_scope_sidecars`); *task_graph* the tasks keyed by bare
    name, which ``depends-on`` and the runnable check read. *root* is a
    qualified id.

    One line per record, indented by containment depth: ``NAME [status]`` (a
    task by bare name, a spec as ``spec/NAME``), with a trailing
    `` (runnable)`` marker and/or `` depends-on: dep (status), …`` suffix on a
    task when applicable. Each parent's children follow its ``child-order``
    (:func:`graph.order_children`): ordered children first, the rest by name. A
    task's ``depends-on`` targets are rendered as an edge annotation on its own
    line, never as separate subtree nodes.

    The ``(runnable)`` marker is restricted to *leaves of the whole graph*
    (:func:`graph.leaves`), not merely leaves of this subtree — a task that is
    itself ``ready`` with every dependency ``done`` but has children of its own
    is never marked runnable (only leaf tasks are directly actionable).

    A defensive ``visited`` guard prevents infinite recursion if the on-disk
    sidecars somehow encode a ``parent`` cycle (write-time guards prevent this
    in the normal path, but this is a read-only view over whatever is on
    disk).
    """
    from ..record import graph as graph_mod

    scope_leaves = set(graph_mod.leaves(scope_graph))
    runnable_leaves = {
        f"task/{name}" for name in graph_mod.runnable(task_graph)
    } & scope_leaves
    lines: list[str] = []
    visited: set[str] = set()

    # Build the parent -> children adjacency once, up front, instead of
    # scanning the whole graph per node visited (O(V^2) for a V-node subtree).
    children_map: dict[str, list[str]] = {}
    for child, parent in graph_mod.parent_edges(scope_graph).items():
        children_map.setdefault(parent, []).append(child)

    def _status(qualified_id: str) -> str:
        return scope_graph.get(qualified_id, {}).get("status", "unknown")

    def _depends_on_suffix(qualified_id: str) -> str:
        kind, _, name = qualified_id.partition("/")
        if kind != "task":
            return ""
        deps = task_graph.get(name, {}).get("depends-on") or []
        if not deps:
            return ""
        rendered = ", ".join(
            f"{dep} ({task_graph.get(dep, {}).get('status', 'unknown')})" for dep in deps
        )
        return f" depends-on: {rendered}"

    def _walk(qualified_id: str, depth: int) -> None:
        if qualified_id in visited:
            return
        visited.add(qualified_id)
        marker = " (runnable)" if qualified_id in runnable_leaves else ""
        lines.append(
            f"{'  ' * depth}{_display(qualified_id)} [{_status(qualified_id)}]"
            f"{marker}{_depends_on_suffix(qualified_id)}"
        )
        order = scope_graph.get(qualified_id, {}).get("child-order")
        for child in graph_mod.order_children(order, children_map.get(qualified_id, [])):
            _walk(child, depth + 1)

    _walk(root, 0)
    return "\n".join(lines)


def _cmd_task_graph(args) -> int:
    """``lore task graph NAME [--vault NAME]`` — print the containment subtree
    rooted at NAME.

    NAME is ordinarily a bare task name (resolved as ``task/NAME``); it may
    also be given as an explicit ``<kind>/<name>`` (the same grammar
    ``record show`` uses), which is how a spec is named as the root. Any kind
    other than a spec or a task (e.g. an ``area`` record) gets a specific
    "not a task or spec" error rather than a misleading "no task named" one. Resolution scans every configured vault
    (:func:`record._find_current_record_location`), matching how every other
    read/update path locates a record without routing flags.

    ``--vault NAME`` mirrors ``record show --vault`` exactly: resolved via
    :func:`record._resolve_named_vault`, then a direct
    ``record_store.locate_record(vault_root=...)`` in exactly that vault — no
    scan fallback. This is the same collision fix ``record show --vault``
    applies: a same-named task across more than one configured vault, where
    the cwd-blind scan's first match may not be the vault the caller means.
    An unknown ``--vault`` name, or a named vault that does not hold the
    task, errors ``lore: <msg>`` + nonzero — no scan fallback. Omitting
    ``--vault`` preserves the current scan behavior unchanged.
    """
    from ..record import store as record_store_mod

    name = getattr(args, "name", None)
    record_id = name if "/" in name else f"task/{name}"

    vault_name = getattr(args, "vault", None)
    if vault_name:
        named_vault = _resolve_named_vault(vault_name)
        if named_vault is None:
            return 1
        try:
            location = record_store_mod.locate_record(
                record_id, vault_root=str(named_vault.path)
            )
        except record_store_mod.RecordNotFoundError:
            print(f"lore: no task named {name!r}", file=sys.stderr)
            return 1
        except record_store_mod.InvalidRecordIdError as exc:
            print(f"lore: {exc}", file=sys.stderr)
            return 1
    else:
        try:
            location = _find_current_record_location(record_id)
        except record_store_mod.RecordNotFoundError:
            print(f"error: no task named {name!r}", file=sys.stderr)
            return 1
        except record_store_mod.InvalidRecordIdError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    if location.kind not in ("task", "spec"):
        print(
            f"error: {location.record_id} is a {location.kind!r} record, not a task or spec",
            file=sys.stderr,
        )
        return 1

    scope_graph = guards_mod.load_scope_sidecars(location.vault_root)
    task_graph = guards_mod.load_task_sidecars(location.vault_root)
    print(_render_task_graph(scope_graph, task_graph, f"{location.kind}/{location.name}"))
    return 0


def cmd_task(args) -> int:
    """Dispatch ``lore task <action>`` — ``graph``."""
    action = getattr(args, "task_action", None)
    if action == "graph":
        return _cmd_task_graph(args)
    print(
        f"lore task: unknown action {action!r}. Use 'lore task graph'.",
        file=sys.stderr,
    )
    return 1


def add_task_subparser(sub) -> None:
    """Register the ``task`` command parser and its ``graph`` action."""
    p_task = sub.add_parser(
        "task",
        help="Read-only task-graph views (containment + depends-on)",
    )
    p_task_sub = p_task.add_subparsers(dest="task_action", required=True)

    p_task_graph = p_task_sub.add_parser(
        "graph",
        help="Render the containment subtree + depends-on edges rooted at NAME",
    )
    p_task_graph.add_argument(
        "name",
        metavar="NAME",
        help="Task name to root the graph at (or an explicit task/<name> or spec/<name>)",
    )
    p_task_graph.add_argument(
        "--vault", dest="vault", default=None, metavar="NAME",
        help="Locate the root task in exactly this configured vault by name, "
             "instead of scanning every vault in config order.",
    )
    p_task_graph.set_defaults(func=cmd_task)
