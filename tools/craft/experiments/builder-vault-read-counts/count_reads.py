#!/usr/bin/env python3
"""Count what each executor run read from the vault, from its transcript.

One-time instrument for the post-change measurement of the builder's vault reading: run it over the
executor transcripts (one Claude Code session JSONL file per run) of a window and compare the counts
per run between windows. It counts `lore record show` commands the run executed through its Bash
tool; text in a message or a tool result never counts.

Per run:
- parent_plan_shows: shows of a `task/` record other than the run's own task. The run's own task is
  the last `task/<slug>` the dispatch (the transcript's first user message) names: a plan run's
  dispatch names the plan first and the task second, a standalone run's names only the task. A run
  whose dispatch names no task record counts none.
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


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


def _shown_record(command: str) -> str | None:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    for i in range(1, len(tokens) - 1):
        if tokens[i] == "record" and tokens[i + 1] == "show" and Path(tokens[i - 1]).name == "lore":
            rest = iter(tokens[i + 2:])
            for tok in rest:
                if tok in VALUE_FLAGS:
                    next(rest, None)
                elif not tok.startswith("-"):
                    return tok
    return None


def count_run(path: Path) -> dict:
    dispatch = None
    shown: list[str] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        message = json.loads(line).get("message") or {}
        content = message.get("content", [])
        if dispatch is None and message.get("role") == "user":
            dispatch = _text(content)
        if message.get("role") != "assistant" or isinstance(content, str):
            continue
        for block in content:
            if block.get("type") == "tool_use" and block.get("name") == "Bash":
                ref = _shown_record((block.get("input") or {}).get("command", ""))
                if ref:
                    shown.append(ref)
    named = TASK_REF.findall(dispatch or "")
    own = named[-1] if named else None
    seen: set[str] = set()
    parent = repeats = area_adr = 0
    for ref in shown:
        if ref in seen:
            repeats += 1
        seen.add(ref)
        if ref.startswith(("area/", "adr/")):
            area_adr += 1
        elif own and ref.startswith("task/") and ref != own:
            parent += 1
    return {
        "transcript": str(path),
        "own_task": own,
        "parent_plan_shows": parent,
        "repeat_shows": repeats,
        "area_adr_shows": area_adr,
    }


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: count_reads.py TRANSCRIPT...", file=sys.stderr)
        return 2
    runs = [count_run(Path(p)) for p in argv]
    totals = {"runs": len(runs)}
    for key in ("parent_plan_shows", "repeat_shows", "area_adr_shows"):
        totals[key] = sum(r[key] for r in runs)
    print(json.dumps({"runs": runs, "totals": totals}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
