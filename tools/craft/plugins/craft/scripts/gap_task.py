#!/usr/bin/env python3
"""Gap task lookup — reads one `<vault>/task/<name>` through an injectable lore runner
and says whether it is a gap task a stopgap criterion can lean on.

Usage:
    gap_task.py status <vault>/task/<name>

States (`status()` returns a `GapStatus`; the command prints the state word):

    live            a gap task that is neither done nor dropped      exit 0
    done            the means the criterion waited for now exists    exit 1
    dropped         dropped or superseded: the means will not come   exit 1
    missing         the vault is readable and holds no such task     exit 1
    not-a-gap-task  no `craft/gap=true` label, or not exactly one
                    `**Means:**` line in the body                    exit 1
    could-not-check lore failed, the vault is not configured or
                    readable, or the link is not a plain vault and
                    task name                                        exit 2

A task is read with `lore record show task/<name> --vault <v> --json`. Lore gives no
reason marker, so a failure is mapped from its stderr through `STDERR_REASONS`;
anything unmapped is could-not-check. A deleted vault directory reads as "record not
found", so the vault's directory is resolved with `lore vault ls` first and must be a
directory before "record not found" is believed (`resolve_vault_path`).

`vault` and `name` are shape-checked (`valid_link`) before any lore call: a leading
`-`, a `/`, or `..` never reaches the runner.

The runner is `runner(argv, stdin=None) -> CompletedProcess`; an `OSError` or timeout
from it is a 127 result, never an exception. The default runs the real `lore`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, NamedTuple

LIVE = "live"
DONE = "done"
DROPPED = "dropped"
MISSING = "missing"
NOT_A_GAP_TASK = "not-a-gap-task"
COULD_NOT_CHECK = "could-not-check"

GAP_LABEL = "craft/gap"
_NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
_LINK_RE = re.compile(r"([^/]+)/task/([^/]+)")
_MEANS_LINE_RE = re.compile(r"^\*\*Means:\*\*", re.MULTILINE)
_DEAD_STATUSES = frozenset({"dropped", "superseded"})

# Fragments of lore's stderr that say why a read failed, in match order.
STDERR_REASONS = (
    ("record not found", MISSING),
    ("is not configured", COULD_NOT_CHECK),
    ("permission denied", COULD_NOT_CHECK),
)


class GapStatus(NamedTuple):
    state: str
    detail: str = ""


def default_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    import found_work

    return found_work.lore_runner(argv, stdin)


def call(runner, argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return runner(argv, stdin)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(argv, 127, "", str(e))


def valid_name(name: str) -> bool:
    return _NAME_RE.fullmatch(name) is not None and ".." not in name


def valid_link(vault: str, name: str) -> bool:
    return valid_name(vault) and valid_name(name)


def stderr_state(stderr: str) -> str:
    """The state lore's stderr maps to; could-not-check when no fragment matches."""
    lowered = stderr.lower()
    for fragment, state in STDERR_REASONS:
        if fragment in lowered:
            return state
    return COULD_NOT_CHECK


def resolve_vault_path(vault: str, runner) -> tuple[Path | None, str]:
    """The readable directory of a configured vault, or (None, why not)."""
    done = call(runner, ["vault", "ls"])
    if done.returncode != 0:
        return None, f"lore vault ls failed: {done.stderr.strip()[:120]}"
    for line in done.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) >= 3 and fields[0] == vault:
            path = Path(fields[2])
            if path.is_dir():
                return path, ""
            return None, f"vault {vault!r} has no directory on this host"
    return None, f"vault {vault!r} is not configured on this host"


def status(vault: str, name: str, runner=None) -> GapStatus:
    if not valid_link(vault, name):
        return GapStatus(COULD_NOT_CHECK, f"{vault}/task/{name} is not a plain <vault>/task/<name> link")
    runner = runner or default_runner
    path, why = resolve_vault_path(vault, runner)
    if path is None:
        return GapStatus(COULD_NOT_CHECK, why)
    done = call(runner, ["record", "show", f"task/{name}", "--vault", vault, "--json"])
    if done.returncode != 0:
        reason = stderr_state(done.stderr)
        if reason == MISSING:
            return GapStatus(MISSING, f"{vault}/task/{name} does not exist")
        return GapStatus(COULD_NOT_CHECK, f"lore could not read {vault}/task/{name}: {done.stderr.strip()[:120]}")
    try:
        record = json.loads(done.stdout)
        sidecar = record["sidecar"]
        labels = sidecar.get("labels") or {}
        task_status = sidecar["status"]
        body = record["body"]
        if not isinstance(body, str) or not isinstance(labels, dict):
            raise TypeError("unexpected record shape")
    except (ValueError, KeyError, TypeError, AttributeError):
        return GapStatus(COULD_NOT_CHECK, f"lore returned an unreadable record for {vault}/task/{name}")
    if labels.get(GAP_LABEL) != "true":
        return GapStatus(NOT_A_GAP_TASK, f"{vault}/task/{name} lacks the {GAP_LABEL} label")
    means = len(_MEANS_LINE_RE.findall(body))
    if means != 1:
        return GapStatus(NOT_A_GAP_TASK, f"{vault}/task/{name} has {means} **Means:** lines, not exactly one")
    if task_status == "done":
        return GapStatus(DONE)
    if task_status in _DEAD_STATUSES:
        return GapStatus(DROPPED)
    return GapStatus(LIVE)


def _cmd_status(args: argparse.Namespace, runner) -> int:
    m = _LINK_RE.fullmatch(args.link)
    result = (
        status(m.group(1), m.group(2), runner)
        if m
        else GapStatus(COULD_NOT_CHECK, f"{args.link!r} is not <vault>/task/<name>")
    )
    print(result.state)
    if result.detail:
        print(f"gap-task: {result.detail}", file=sys.stderr)
    if result.state == LIVE:
        return 0
    return 2 if result.state == COULD_NOT_CHECK else 1


def main(argv: list[str], runner: Callable | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gap_task.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("status", help="read one <vault>/task/<name>")
    p.add_argument("link")
    args = parser.parse_args(argv)
    return _cmd_status(args, runner or default_runner)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
