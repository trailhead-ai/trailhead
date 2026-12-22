"""``lore task`` — read-only task-graph views over specs and tasks.

A thin renderer over ``record/graph.py`` (the pure edge-map/query module) and
``record/guards.py``'s task-sidecar loader + ``cli/record.py``'s multi-vault
record locator — this module reuses all three rather than re-deriving graph
traversal or vault resolution. It never writes; it is the read counterpart to
the ``--parent``/``--child-order``/``--depends-on`` write-time guards in
``record/guards.py``. ``graph`` prints a scope's whole tree; ``next`` answers
which one record in it to do next. Containment spans specs and tasks; ``depends-on`` and
the runnable marker are task-only.
"""
from __future__ import annotations

import json
import sys

from ..record import graph as graph_mod
from ..record import guards as guards_mod
from .record import _find_current_record_location, _printable, _resolve_named_vault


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
    scope_leaves = set(graph_mod.leaves(scope_graph))
    runnable_leaves = {
        f"task/{name}" for name in graph_mod.runnable(task_graph)
    } & scope_leaves
    lines: list[str] = []
    visited: set[str] = set()

    children_map = graph_mod.ordered_children_map(scope_graph)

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
        for child in children_map.get(qualified_id, []):
            _walk(child, depth + 1)

    _walk(root, 0)
    return "\n".join(lines)


def _locate_scope(args):
    """Locate the spec or task ``args.name`` names, or print why not and return ``None``.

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
            return None
        try:
            location = record_store_mod.locate_record(
                record_id, vault_root=str(named_vault.path)
            )
        except record_store_mod.RecordNotFoundError:
            print(f"lore: no task named {name!r}", file=sys.stderr)
            return None
        except record_store_mod.InvalidRecordIdError as exc:
            print(f"lore: {exc}", file=sys.stderr)
            return None
    else:
        try:
            location = _find_current_record_location(record_id)
        except record_store_mod.RecordNotFoundError:
            print(f"error: no task named {name!r}", file=sys.stderr)
            return None
        except record_store_mod.InvalidRecordIdError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return None

    if location.kind not in ("task", "spec"):
        print(
            f"error: {location.record_id} is a {location.kind!r} record, not a task or spec",
            file=sys.stderr,
        )
        return None

    return location


def _cmd_task_graph(args) -> int:
    """``lore task graph NAME [--vault NAME]`` — print the containment subtree
    rooted at NAME (located by :func:`_locate_scope`).
    """
    location = _locate_scope(args)
    if location is None:
        return 1
    scope_graph = guards_mod.load_scope_sidecars(location.vault_root)
    task_graph = guards_mod.load_task_sidecars(location.vault_root)
    print(_render_task_graph(scope_graph, task_graph, f"{location.kind}/{location.name}"))
    return 0


def _cmd_task_next(args) -> int:
    """``lore task next NAME [--vault NAME] [--json]`` — print the one record to do
    next beneath NAME (:func:`graph.next_in_scope`; NAME per :func:`_locate_scope`).

    Plain output is ``KIND/NAME [status]``, or a sentence when nothing is next.
    ``--json`` prints ``{"next": {"kind", "name", "title", "status"}}``, with
    ``{"next": null}`` when nothing is; both exit 0. A spec or task record in the
    vault that cannot be read could hold the answer or change it, so the command
    then names each one on stderr, prints no answer and exits nonzero.
    """
    location = _locate_scope(args)
    if location is None:
        return 1

    scope_graph: dict[str, dict] = {}
    unreadable: list[tuple[str, str]] = []
    for kind in sorted(graph_mod.SCOPE_KINDS):
        sidecars, warnings = guards_mod.load_kind_sidecars_with_warnings(
            location.vault_root, kind
        )
        scope_graph.update({f"{kind}/{name}": sidecar for name, sidecar in sidecars.items()})
        unreadable += warnings
    root = f"{location.kind}/{location.name}"
    if root not in scope_graph and not unreadable:
        unreadable.append((f"{root}.json", "sidecar is missing"))
    if unreadable:
        for path, message in unreadable:
            print(f"error: {_printable(f'{path}: {message}')}", file=sys.stderr)
        return 1

    found = graph_mod.next_in_scope(scope_graph, root)
    if args.json:
        record = None
        if found is not None:
            kind, _, name = found.partition("/")
            sidecar = scope_graph[found]
            record = {
                "kind": kind, "name": name,
                "title": sidecar.get("title"), "status": sidecar.get("status"),
            }
        print(json.dumps({"next": record}, indent=2))
    elif found is None:
        print(f"nothing is next in {root}")
    else:
        print(_printable(f"{found} [{scope_graph[found].get('status')}]"))
    return 0


def cmd_task(args) -> int:
    """Dispatch ``lore task <action>`` — ``graph`` or ``next``."""
    action = getattr(args, "task_action", None)
    if action == "graph":
        return _cmd_task_graph(args)
    if action == "next":
        return _cmd_task_next(args)
    print(
        f"lore task: unknown action {action!r}. Use 'lore task graph' or 'lore task next'.",
        file=sys.stderr,
    )
    return 1


def add_task_subparser(sub) -> None:
    """Register the ``task`` command parser and its ``graph`` and ``next`` actions."""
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

    p_task_next = p_task_sub.add_parser(
        "next",
        help="Print the one record to do next beneath NAME, by the rule Outpost's In flight tab uses",
    )
    p_task_next.add_argument(
        "name",
        metavar="NAME",
        help="Task name of the scope (or an explicit task/<name> or spec/<name>)",
    )
    p_task_next.add_argument(
        "--vault", dest="vault", default=None, metavar="NAME",
        help="Locate the scope in exactly this configured vault by name, "
             "instead of scanning every vault in config order.",
    )
    p_task_next.add_argument(
        "--json", action="store_true",
        help='Print {"next": {kind, name, title, status}}, or {"next": null} when nothing is next.',
    )
    p_task_next.set_defaults(func=cmd_task)
