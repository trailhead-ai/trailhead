#!/usr/bin/env python3
"""Count what each executor run read from the vault, from its transcript.

One-time instrument for the post-change measurement of the builder's vault reading: run it over the
executor transcripts (one Claude Code session JSONL file per run) of a window and compare the counts
per run between windows. It counts `lore record show` commands the run executed through its Bash
tool; text in a message or a tool result never counts.

Per run:
- parent_plan_shows: shows of a `task/` record other than the run's own task and the earlier tasks the
  dispatch names as dependencies. The run's own task is the last `task/<slug>` the dispatch (the
  transcript's first user message) names outside any `<tag attr="…">…</tag>` fence (forwarded lesson
  text lives in those) and outside a dependency clause (a line starting at "Earlier tasks" or
  "depends on", plus the bulleted lines under it): a plan run's dispatch names the plan first and the
  task second, a standalone run's names only the task. A run whose dispatch names no task record
  counts none.
- repeat_shows: shows of a record the run had already shown.
- area_adr_shows: shows of an `area/` or `adr/` record.

usage: count_reads.py TRANSCRIPT...   prints one JSON object: {"runs": [...], "totals": {...}}
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

TASK_REF = re.compile(r"\btask/[a-z0-9][a-z0-9-]*")
VALUE_FLAGS = {"--vault", "--session-id"}
SEPARATOR_CHARS = set(";&|()<>")
DEPENDENCY_CLAUSE = re.compile(
    r"(?im)(?:earlier tasks?|depends? on)\b.*(?:\n[ \t]*(?:[-*]|\d+[.)])[ \t].*)*"
)
FENCED = re.compile(r"<([A-Za-z][\w-]*)(?:\s[^>]*)?>.*?</\1>", re.S)


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


def _segments(command: str) -> list[list[str]]:
    segments: list[list[str]] = []
    for line in command.splitlines():
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            lexer.commenters = ""
            tokens = list(lexer)
        except ValueError:
            tokens = [t for part in re.split(r"[;&|]+", line) for t in part.split()]
        current: list[str] = []
        for tok in tokens:
            if set(tok) <= SEPARATOR_CHARS:
                segments.append(current)
                current = []
            else:
                current.append(tok)
        segments.append(current)
    return [s for s in segments if s]


def _shown_records(command: str) -> list[str]:
    shown = []
    for tokens in _segments(command):
        for j, tok in enumerate(tokens):
            if Path(tok).name != "lore":
                continue
            rest = iter(tokens[j + 1:])
            for tok in rest:
                if tok in VALUE_FLAGS:
                    next(rest, None)
                elif not tok.startswith("-"):
                    break
            else:
                break
            if tok != "record" or next(rest, None) != "show":
                break
            for tok in rest:
                if tok in VALUE_FLAGS:
                    next(rest, None)
                elif not tok.startswith("-"):
                    shown.append(tok)
                    break
            break
    return shown


def _own_task_and_dependencies(dispatch: str) -> tuple[str | None, set[str]]:
    unfenced = FENCED.sub("", dispatch)
    dependencies = {ref for clause in DEPENDENCY_CLAUSE.finditer(unfenced) for ref in TASK_REF.findall(clause.group())}
    named = TASK_REF.findall(DEPENDENCY_CLAUSE.sub("", unfenced))
    return (named[-1] if named else None), dependencies


def _blocks(content) -> list:
    return content if isinstance(content, list) else []


def count_run(path: Path) -> dict:
    dispatch = None
    shown: list[str] = []
    skipped = 0
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            skipped += 1
            continue
        message = entry.get("message") if isinstance(entry, dict) else None
        if message is None:
            if not isinstance(entry, dict):
                skipped += 1
            continue
        if not isinstance(message, dict):
            skipped += 1
            continue
        content = message.get("content")
        if not isinstance(content, (str, list)):
            content = []
        if dispatch is None and message.get("role") == "user":
            dispatch = _text(content)
        if message.get("role") != "assistant" or isinstance(content, str):
            continue
        bad_block = False
        for block in _blocks(content):
            if not isinstance(block, dict):
                bad_block = True
                continue
            if block.get("type") == "tool_use" and block.get("name") == "Bash":
                tool_input = block.get("input")
                command = tool_input.get("command") if isinstance(tool_input, dict) else None
                if isinstance(command, str):
                    shown.extend(_shown_records(command))
        skipped += bad_block
    own, dependencies = _own_task_and_dependencies(dispatch or "")
    seen: set[str] = set()
    parent = repeats = area_adr = 0
    for ref in shown:
        if ref in seen:
            repeats += 1
        seen.add(ref)
        if ref.startswith(("area/", "adr/")):
            area_adr += 1
        elif own and ref.startswith("task/") and ref != own and ref not in dependencies:
            parent += 1
    return {
        "transcript": str(path),
        "own_task": own,
        "parent_plan_shows": parent,
        "repeat_shows": repeats,
        "area_adr_shows": area_adr,
        "skipped_lines": skipped,
    }


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: count_reads.py TRANSCRIPT...", file=sys.stderr)
        return 2
    runs = []
    for path in argv:
        try:
            runs.append(count_run(Path(path)))
        except OSError as err:
            print(f"{path}: cannot read: {err.strerror or err}", file=sys.stderr)
    for run in runs:
        if run["skipped_lines"]:
            print(f"{run['transcript']}: skipped {run['skipped_lines']} lines", file=sys.stderr)
    totals = {"runs": len(runs)}
    for key in ("parent_plan_shows", "repeat_shows", "area_adr_shows"):
        totals[key] = sum(r[key] for r in runs)
    print(json.dumps({"runs": runs, "totals": totals}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
