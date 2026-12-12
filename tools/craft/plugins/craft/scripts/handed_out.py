#!/usr/bin/env python3
"""Handed out: the record, on a slice parent, of every task a build handed to an executor.

    handed_out.py mark --parent P --task T
    handed_out.py read --parent P

`P` is the slice parent's task name and `T` the name of one of its children, each bare or `task/<name>`. The record is
the parent's `craft/handed-out` label: a comma-separated list of bare task names in dispatch order. A build marks a
task before it dispatches the executor, so a task an executor is working on is marked for as long as it is `ready`,
the task whose executor reports a spec change included.

`mark` reads the parent, checks `T` is a child of `P` (its `parent` is `P`), and appends `T` to the list with
`lore record update --base <revision just read>`; a name already listed is left alone and nothing is written. A write
against a parent whose body changed since the read is refused. The label is written only when it is readable.
`read` prints the list.

Exit 0 is success: stdout `outcome: marked` or `outcome: already-marked` (then `names: <list>`), or `outcome: read`
and `names: <list>` (empty for a parent with no label). Exit 1 is a refusal, stdout `outcome: refused` and
`reason-code: <code>`, nothing written:

    not-a-child       T is not a task whose parent is P
    stale             the parent's body changed between the read and the write
    unreadable-mark   the label is not a comma list of safe task names; a caller treats it as every child handed out,
                      never as none

Exit 2 (stderr `handed_out.py: reason-code: ...`) is a script that could not run: `invalid-name` (a name fails the
safe shape; lore is not called), `invalid-arguments`, `parent-not-found`, `lore-failed`, `lore-too-old`.

Other scripts call `read_handed_out(runner, parent)`, which returns the names or raises `Refusal` (`unreadable-mark`),
and `mark_task(runner, parent, task)`, which marks as the command does and raises `Refusal` for each refusal.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followup_gather as gather  # noqa: E402
import plan_write  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "handed_out.py"
LABEL = "craft/handed-out"
_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def _bare(name: str) -> str:
    name = name.removeprefix("task/")
    if _NAME_RE.fullmatch(name) is None or ".." in name:
        raise Refusal("a parent or task name has a shape that cannot be used", "invalid-name", 2)
    sw.check_names(name)
    return name


def _names(value: object) -> list[str]:
    if not isinstance(value, str):
        raise Refusal(f"the {LABEL} label is not a string", "unreadable-mark", 1)
    names = value.split(",")
    if any(_NAME_RE.fullmatch(n) is None or ".." in n for n in names):
        raise Refusal(f"the {LABEL} label is not a comma list of task names", "unreadable-mark", 1)
    return names


def _held(read: plan_write.ParentRead) -> list[str]:
    labels = gather._labels(read.sidecar)
    return _names(labels[LABEL]) if LABEL in labels else []


def read_handed_out(runner, parent: str) -> list[str]:
    """The names on `parent`'s craft/handed-out label in dispatch order; `Refusal` `unreadable-mark` when the label
    is not a comma list of safe task names."""
    return _held(plan_write._read_parent(runner, _bare(parent)))


def _is_child(runner, vault: str, parent: str, task: str) -> bool:
    try:
        sidecar = gather._show(runner, vault, f"task/{task}")
    except gather.GatherError as err:
        raise sw.refusal_from(err)
    return sidecar is not None and sidecar.get("kind") == "task" and sidecar.get("parent") == parent


def _mark(runner, parent: str, task: str) -> tuple[str, list[str]]:
    read = plan_write._read_parent(runner, parent)
    held = _held(read)
    if not _is_child(runner, read.vault, parent, task):
        raise Refusal(f"task/{task} is not a child of task/{parent}", "not-a-child", 1)
    if task in held:
        return "already-marked", held
    names = [*held, task]
    argv = [*sw.update_argv(f"task/{parent}", read.vault, read.revision), "--label", f"{LABEL}={','.join(names)}"]
    try:
        done = runner(argv, stdin=None)
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        if sw.revision_changed(runner, read.vault, f"task/{parent}", read.revision, "parent-not-found"):
            raise Refusal(f"task/{parent} changed after it was read, so nothing was written", "stale", 1)
        raise Refusal(f"lore could not set the {LABEL} label of task/{parent}", "lore-failed", 2)
    return "marked", names


def mark_task(runner, parent: str, task: str) -> tuple[str, list[str]]:
    """Mark `task` handed out on `parent`: (`marked` or `already-marked`, the names now on the label). Raises
    `Refusal` for every refusal the command prints and for a script failure, with the reason-code the command gives."""
    return _mark(runner, _bare(parent), _bare(task))


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=(__doc__ or "").splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    mark = sub.add_parser("mark")
    mark.add_argument("--parent", required=True)
    mark.add_argument("--task", required=True)
    sub.add_parser("read").add_argument("--parent", required=True)
    return ap.parse_args(argv)


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        parent = _bare(args.parent)
        try:
            if args.command == "mark":
                outcome, names = _mark(runner, parent, _bare(args.task))
            else:
                outcome, names = "read", read_handed_out(runner, parent)
        except Refusal as r:
            if r.exit_code == 2:
                raise
            print("outcome: refused")
            print(f"reason-code: {r.reason_code}")
            return 1
    except Refusal as r:
        return emit_refusal(PROG, r)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome}")
    print(f"names: {','.join(names)}".rstrip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
