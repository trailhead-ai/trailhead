#!/usr/bin/env python3
"""Build start — build's first step: mark the task in progress and name its unfinished dependencies.

Usage:
    build_start.py task/<name> [--vault <v>]

The task is found in the one configured vault that holds it (or only in `--vault`). A task that is
open, ready or blocked is set to `in-progress` through `lore record update`, with `--base <revision
read>`; a task already in progress, or finished, is left as it is. Its `depends-on` entries (bare
task names in the same vault) are each read, and every one not finished (done, dropped or
superseded) is named on a single stdout line:

    unfinished dependencies: task/<a> (open), task/<b> (not found)

Dependencies are advice, never a gate: an unfinished one never stops the status write and never
changes the exit code. The first stdout line says what happened to the task's status.

Exit codes: 0 started (or left as it was); 1 refused (`task-not-found`, `task-ambiguous`); 2 could
not complete (`invalid-name`, `stale-task`, `task-write-failed`, and lore's own).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import lore_read  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe  # noqa: E402

PROG = "build-start"
IN_PROGRESS = "in-progress"
STARTABLE = frozenset({"open", "ready", "blocked"})
FINISHED = frozenset({"done", "dropped", "superseded"})


def _task_name(ref: str) -> str:
    name = ref.removeprefix("task/")
    if "/" in name:
        raise Refusal(f"{ref!r} does not name a task", "invalid-name", 2)
    sw.check_names(name)
    return name


def _find_vault(runner, task_id: str) -> str:
    try:
        vaults = lore_read.list_vaults(runner)
    except lore_read.LoreReadError as err:
        raise sw.refusal_from(err)
    held, failure = [], None
    for vault in vaults:
        try:
            if lore_read._show(runner, vault, task_id) is not None:
                held.append(vault)
        except lore_read.LoreReadError as err:
            failure = err
    if not held and failure is not None:
        raise sw.refusal_from(failure)
    if not held:
        raise Refusal(f"{task_id} was not found in any vault", "task-not-found", 1)
    if len(held) > 1:
        raise Refusal(f"{task_id} is in more than one vault; pass --vault", "task-ambiguous", 1)
    return held[0]


def _read(runner, vault: str, task_id: str):
    sidecar, _body, revision, _layer = sw.read_record(runner, vault, task_id, "task-not-found", personal_only=False)
    return sidecar, revision


def _mark_in_progress(runner, vault: str, task_id: str, status: str, revision: str) -> str:
    if status not in STARTABLE:
        return f"{task_id} is {status}; its status is left as it is"
    done = sw.write_record(runner, [*sw.update_argv(task_id, vault, revision), "--status", IN_PROGRESS], None)
    if done is not None and done.returncode == 0:
        return f"in progress: {task_id}"
    sw.refuse_if_base_rejected(done)
    try:
        landed = _read(runner, vault, task_id)[0].get("status") == IN_PROGRESS
    except Refusal:
        landed = False
    if landed:
        return f"in progress: {task_id}"
    if sw.revision_changed(runner, vault, task_id, revision, "task-not-found"):
        raise Refusal(f"{task_id} changed after it was read", "stale-task", 2)
    raise Refusal(f"lore could not write {task_id}", "task-write-failed", 2)


def _unfinished(runner, vault: str, sidecar: dict) -> list[str]:
    deps = sidecar.get("depends-on")
    unfinished = []
    for dep in deps if isinstance(deps, list) else []:
        if not isinstance(dep, str) or not lore_read._shape_ok(dep):
            unfinished.append(f"{dep!r} (unusable name)")
            continue
        dep_id = f"task/{dep}"
        try:
            dep_sidecar = lore_read._show(runner, vault, dep_id)
        except lore_read.LoreReadError as err:
            unfinished.append(f"{dep_id} (unreadable: {err.reason})")
            continue
        if dep_sidecar is None:
            unfinished.append(f"{dep_id} (not found)")
        elif dep_sidecar["status"] not in FINISHED:
            unfinished.append(f"{dep_id} ({dep_sidecar['status']})")
    return unfinished


def _start(args, runner) -> list[str]:
    name = _task_name(args.task)
    task_id = f"task/{name}"
    if args.vault is not None:
        sw.check_names(args.vault)
    vault = args.vault or _find_vault(runner, task_id)
    sidecar, revision = _read(runner, vault, task_id)
    if sidecar.get("kind") != "task":
        raise Refusal(f"{task_id} is not a task", "task-not-found", 1)
    lines = [_mark_in_progress(runner, vault, task_id, sidecar["status"], revision)]
    unfinished = _unfinished(runner, vault, sidecar)
    if unfinished:
        lines.append("unfinished dependencies: " + ", ".join(unfinished))
    return lines


def main(argv: list[str], runner=None) -> int:
    parser = argparse.ArgumentParser(prog="build_start.py")
    parser.add_argument("task", help="the task to start, as task/<name> or <name>")
    parser.add_argument("--vault")
    args = parser.parse_args(argv)
    try:
        lines = _start(args, runner or lore_read.lore_runner)
    except Refusal as r:
        return emit_refusal(PROG, r)
    for line in lines:
        print(safe(line))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
