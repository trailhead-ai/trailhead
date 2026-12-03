"""pickup_log.py — the pickup log's format (version 1) and its reader.

A camp workspace keeps one append-only log, `craft-pickup.jsonl`, at its root: one JSON object per
line, written by craft rituals at their milestones and read by resume to find unfinished threads.

Entry fields: `format` (the integer 1), `ritual` (slice, plan or execute), `milestone` (start,
wait, wrote or end), and optional `spec`, `task`, `waiting` and `at`.

Reading never trusts the file:
- A line that is not a JSON object, whose format is not the integer 1, or whose ritual or
  milestone is not known is skipped and counted. A skipped line is never an entry, so an
  unreadable or newer-format `end` line cannot close a thread.
- The reader reads at most `MAX_LOG_BYTES` and accepts lines of at most `MAX_LINE_BYTES`; content
  beyond either cap is counted as skipped, never parsed.
- `spec` and `task` are bare record names (`NAME_PATTERN`, no `..`, no leading `-`, at most
  `MAX_NAME_LEN` characters). An entry whose value fails keeps its place but lists the field in its
  `unsafe` list, so a caller must not put that value into a command.
- Text printed from the log goes through `clean_text`, which strips control characters and ANSI
  escapes and caps length.

The workspace root is the nearest ancestor of a directory (itself included) holding a camp
`manifest.json`: a JSON object with `group`, `slug` and `members`, every member's
`worktree_path` lying inside that directory once resolved. A stray `manifest.json` inside a
checked-out repository is therefore never taken for a root.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

LOG_FORMAT = 1
LOG_NAME = "craft-pickup.jsonl"
RITUALS = ("slice", "plan", "execute")
MILESTONES = ("start", "wait", "wrote", "end")
NAME_FIELDS = ("spec", "task")
NAME_PATTERN = re.compile(r"[A-Za-z0-9._-]+")
MAX_NAME_LEN = 100
MAX_LOG_BYTES = 1024 * 1024
MAX_LINE_BYTES = 8192
MAX_TEXT_LEN = 200

_ESCAPES = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x9b[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[@-Z\\-_]"
)
_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _is_camp_manifest(directory: Path) -> bool:
    try:
        data = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not {"group", "slug", "members"} <= data.keys():
        return False
    members = data["members"]
    if not isinstance(members, list):
        return False
    for member in members:
        path = member.get("worktree_path") if isinstance(member, dict) else None
        if not isinstance(path, str) or not path:
            return False
        if not Path(path).resolve().is_relative_to(directory):
            return False
    return True


def find_workspace_root(cwd) -> Path | None:
    start = Path(cwd).resolve()
    for directory in (start, *start.parents):
        if _is_camp_manifest(directory):
            return directory
    return None


def log_path(root) -> Path:
    return Path(root) / LOG_NAME


def is_safe_name(value) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= MAX_NAME_LEN
        and NAME_PATTERN.fullmatch(value) is not None
        and ".." not in value
        and not value.startswith("-")
    )


def _parse(line: bytes):
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict):
        return None
    if type(entry.get("format")) is not int or entry["format"] != LOG_FORMAT:
        return None
    if entry.get("ritual") not in RITUALS or entry.get("milestone") not in MILESTONES:
        return None
    entry["unsafe"] = [f for f in NAME_FIELDS if f in entry and not is_safe_name(entry[f])]
    return entry


def read_log(path, max_bytes: int = MAX_LOG_BYTES, max_line_bytes: int = MAX_LINE_BYTES):
    """Return (entries in file order, count of skipped lines); a missing log is ([], 0)."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(max_bytes + 1)
    except FileNotFoundError:
        return [], 0
    skipped = 0
    if len(data) > max_bytes:
        data = data[:max_bytes]
        data = data[: data.rfind(b"\n") + 1]
        skipped += 1
    entries = []
    for line in data.split(b"\n")[: -1 if data.endswith(b"\n") else None]:
        entry = _parse(line) if len(line) <= max_line_bytes else None
        if entry is None:
            skipped += 1
        else:
            entries.append(entry)
    return entries, skipped


def clean_text(value, limit: int = MAX_TEXT_LEN) -> str:
    text = _CONTROLS.sub("", _ESCAPES.sub("", str(value)))
    return text[:limit]
