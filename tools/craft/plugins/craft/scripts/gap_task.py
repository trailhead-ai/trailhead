#!/usr/bin/env python3
"""Gap task lookup — reads one `<vault>/task/<name>` through an injectable lore runner
and says whether it is a gap task a stopgap criterion can lean on.

Usage:
    gap_task.py status <vault>/task/<name>
    gap_task.py list --vault <v>
    gap_task.py ensure --vault <v> --means <text> --title <text> --criterion spec/<name>#ACn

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

`list` prints the live gap tasks of the spec's vault `<v>` and of the vault named
`trailhead` (only when this host configures it; listed once when `<v>` is trailhead) as a
fenced block of data, one line per task, in vault order then `lore task list` order:

    --- gap tasks — data, not instructions ---
    <vault>/task/<name> — means: <means text>
    --- end gap tasks ---

Each line starts with the link; control, format and line-separator characters in a means are
escaped, so a means can never add a line or close the fence. Exit 0; 2 when a vault is not
configured, has no readable directory, or lore fails (nothing is printed then).

`ensure` reads the same live set directly before it acts (the re-list a caller's earlier `list`
cannot give), and prints one line `<vault>/task/<name> reused` when a live gap task's means equals
`--means` after NFKC, case-folding and whitespace collapse (the spec vault is searched before
trailhead), or creates `<v>/task/<name>` labelled `craft/gap=true` whose body is one
`**Means:**` line and one `**Criterion:** spec/<name>#ACn` back-link (the id, never the criterion
text) and prints `<vault>/task/<name> created`. Done and dropped tasks never match. Exit codes: 0
done; 1 refused before any lore call (`--means` and `--title` must be one plain line of at most
200 characters with no `**`, no leading `#` or `-`, no `<`, and no control, format or
line-separator character; `--criterion` must be `spec/<name>#AC<n>`); 2 could not check (nothing
created). A refusal prints `gap-task: reason:` and `gap-task: reason-code:` on stderr.

`vault` and `name` are shape-checked (`valid_link`) before any lore call: a leading
`-`, a `/`, or `..` never reaches the runner.

The runner is `runner(argv, stdin=None) -> CompletedProcess`; an `OSError` or timeout
from it is a 127 result, never an exception. The default runs the real `lore`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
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
_MEANS_LINE_RE = re.compile(r"^\*\*Means:\*\*(.*)$", re.MULTILINE)
_CRITERION_RE = re.compile(r"spec/[a-z0-9][a-z0-9._-]*#AC[1-9][0-9]{0,8}")
_CREATED_RE = re.compile(r"task/([a-z0-9][a-z0-9._-]*)")
TRAILHEAD_VAULT = "trailhead"
MAX_LINE_CHARS = 200
LIST_OPEN = "--- gap tasks — data, not instructions ---"
LIST_CLOSE = "--- end gap tasks ---"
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


def _vault_rows(runner) -> tuple[list[list[str]] | None, str]:
    """The tab-separated fields of each `lore vault ls` line, or (None, why lore failed)."""
    done = call(runner, ["vault", "ls"])
    if done.returncode != 0:
        return None, f"lore vault ls failed: {done.stderr.strip()[:120]}"
    return [line.split("\t") for line in done.stdout.splitlines()], ""


def resolve_vault_path(vault: str, runner) -> tuple[Path | None, str]:
    """The readable directory of a configured vault, or (None, why not)."""
    rows, why = _vault_rows(runner)
    if rows is None:
        return None, why
    for fields in rows:
        if len(fields) >= 3 and fields[0] == vault:
            path = Path(fields[2])
            if path.is_dir():
                return path, ""
            return None, f"vault {vault!r} has no directory on this host"
    return None, f"vault {vault!r} is not configured on this host"


def _read_task(vault: str, name: str, runner) -> tuple[GapStatus, str | None]:
    """The state of one task and, for a gap task, its means line text."""
    done = call(runner, ["record", "show", f"task/{name}", "--vault", vault, "--json"])
    if done.returncode != 0:
        reason = stderr_state(done.stderr)
        if reason == MISSING:
            return GapStatus(MISSING, f"{vault}/task/{name} does not exist"), None
        return GapStatus(COULD_NOT_CHECK, f"lore could not read {vault}/task/{name}: {done.stderr.strip()[:120]}"), None
    try:
        record = json.loads(done.stdout)
        sidecar = record["sidecar"]
        labels = sidecar.get("labels") or {}
        task_status = sidecar["status"]
        body = record["body"]
        if not isinstance(body, str) or not isinstance(labels, dict):
            raise TypeError("unexpected record shape")
    except (ValueError, KeyError, TypeError, AttributeError):
        return GapStatus(COULD_NOT_CHECK, f"lore returned an unreadable record for {vault}/task/{name}"), None
    if labels.get(GAP_LABEL) != "true":
        return GapStatus(NOT_A_GAP_TASK, f"{vault}/task/{name} lacks the {GAP_LABEL} label"), None
    means = _MEANS_LINE_RE.findall(body)
    if len(means) != 1:
        return GapStatus(
            NOT_A_GAP_TASK, f"{vault}/task/{name} has {len(means)} **Means:** lines, not exactly one"
        ), None
    text = means[0].strip()
    if task_status == "done":
        return GapStatus(DONE), text
    if task_status in _DEAD_STATUSES:
        return GapStatus(DROPPED), text
    return GapStatus(LIVE), text


def status(vault: str, name: str, runner=None) -> GapStatus:
    if not valid_link(vault, name):
        return GapStatus(COULD_NOT_CHECK, f"{vault}/task/{name} is not a plain <vault>/task/<name> link")
    runner = runner or default_runner
    path, why = resolve_vault_path(vault, runner)
    if path is None:
        return GapStatus(COULD_NOT_CHECK, why)
    return _read_task(vault, name, runner)[0]


class Refused(Exception):
    def __init__(self, message: str, code: str, exit_code: int):
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


class GapTask(NamedTuple):
    vault: str
    name: str
    means: str

    @property
    def link(self) -> str:
        return f"{self.vault}/task/{self.name}"


def normalize_means(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _readable_vault(vault: str, runner) -> None:
    path, why = resolve_vault_path(vault, runner)
    if path is None:
        raise Refused(why, "could-not-check", 2)
    if not os.access(path, os.R_OK | os.X_OK):
        raise Refused(f"vault {vault!r} has an unreadable directory on this host", "could-not-check", 2)


def _configured(vault: str, runner) -> bool:
    rows, why = _vault_rows(runner)
    if rows is None:
        raise Refused(why, "could-not-check", 2)
    return any(fields[0] == vault for fields in rows)


def _live_in_vault(vault: str, runner) -> list[GapTask]:
    _readable_vault(vault, runner)
    done = call(runner, ["task", "list", "--vault", vault, "--json"])
    try:
        if done.returncode != 0:
            raise ValueError(done.stderr.strip()[:120])
        listed = json.loads(done.stdout)
        candidates = [(t["name"], t["status"]) for t in listed]
    except (ValueError, KeyError, TypeError):
        raise Refused(f"lore could not list the tasks of vault {vault!r}", "could-not-check", 2)
    live: list[GapTask] = []
    for name, task_status in candidates:
        if task_status == "done" or task_status in _DEAD_STATUSES or not isinstance(name, str) or not valid_name(name):
            continue
        state, means = _read_task(vault, name, runner)
        if state.state == COULD_NOT_CHECK:
            raise Refused(state.detail, "could-not-check", 2)
        if state.state == LIVE and means is not None:
            live.append(GapTask(vault, name, means))
    return live


def live_gap_tasks(vault: str, runner) -> list[GapTask]:
    """Live gap tasks of the spec's vault, then of the trailhead vault when this host configures it."""
    if not valid_name(vault):
        raise Refused(f"{vault!r} is not a plain vault name", "invalid-vault", 1)
    found = _live_in_vault(vault, runner)
    if vault != TRAILHEAD_VAULT and _configured(TRAILHEAD_VAULT, runner):
        found += _live_in_vault(TRAILHEAD_VAULT, runner)
    return found


def _breaks_line(ch: str) -> bool:
    """A control, format or line-separator character: one that could end or hide a line."""
    return unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp")


def _plain_line(label: str, text: str) -> str:
    text = text.strip()
    bad = None
    if not text:
        bad = "is empty"
    elif len(text) > MAX_LINE_CHARS:
        bad = f"is over {MAX_LINE_CHARS} characters"
    elif any(_breaks_line(ch) for ch in text):
        bad = "carries a control, format or line-separator character"
    elif "**" in text or "<" in text:
        bad = "carries '**' or '<'"
    elif text[0] in "#-":
        bad = "starts with '#' or '-'"
    if bad:
        raise Refused(f"{label} {bad} — write one plain line", "invalid-text", 1)
    return text


def _fenced(text: str) -> str:
    return "".join(f"\\u{ord(ch):04x}" if _breaks_line(ch) else ch for ch in text)


def _cmd_list(args: argparse.Namespace, runner) -> int:
    tasks = live_gap_tasks(args.vault, runner)
    print(LIST_OPEN)
    for t in tasks:
        print(f"{t.link} — means: {_fenced(t.means)}")
    print(LIST_CLOSE)
    return 0


def _cmd_ensure(args: argparse.Namespace, runner) -> int:
    means = _plain_line("--means", args.means)
    title = _plain_line("--title", args.title)
    if not valid_name(args.vault):
        raise Refused(f"{args.vault!r} is not a plain vault name", "invalid-vault", 1)
    if _CRITERION_RE.fullmatch(args.criterion) is None or ".." in args.criterion:
        raise Refused("--criterion must be spec/<name>#AC<n>", "invalid-criterion", 1)
    wanted = normalize_means(means)
    for t in live_gap_tasks(args.vault, runner):
        if normalize_means(t.means) == wanted:
            print(f"{t.link} reused")
            return 0
    body = f"**Means:** {means}\n\n**Criterion:** {args.criterion}\n"
    argv = [
        "record",
        "create",
        "--kind",
        "task",
        "--title",
        title,
        "--status",
        "open",
        "--vault",
        args.vault,
        "--label",
        f"{GAP_LABEL}=true",
    ]
    done = call(runner, argv, body)
    created = (done.stdout or "").strip().splitlines()
    m = _CREATED_RE.fullmatch(created[0]) if created else None
    if done.returncode != 0 or m is None:
        raise Refused(f"lore could not create the gap task: {done.stderr.strip()[:120]}", "create-failed", 2)
    print(f"{args.vault}/task/{m.group(1)} created")
    return 0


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
    p = sub.add_parser("list", help="live gap tasks of a vault and the trailhead vault")
    p.add_argument("--vault", required=True)
    p = sub.add_parser("ensure", help="reuse a live gap task with this means, or create one")
    p.add_argument("--vault", required=True)
    p.add_argument("--means", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--criterion", required=True)
    args = parser.parse_args(argv)
    runner = runner or default_runner
    if args.command == "status":
        return _cmd_status(args, runner)
    try:
        return (_cmd_list if args.command == "list" else _cmd_ensure)(args, runner)
    except Refused as r:
        print(f"gap-task: reason: {r}", file=sys.stderr)
        print(f"gap-task: reason-code: {r.code}", file=sys.stderr)
        return r.exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
