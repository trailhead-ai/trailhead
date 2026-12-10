#!/usr/bin/env python3
"""Decisions gate — reads a spec's `## Decisions` list and says whether each landing exists in the spec.

Usage:
    lore record show spec/<name> | decisions_gate.py parse

The spec body arrives on stdin. `parse` prints one JSON document: `has-section` and `entries`, each entry with
its key, number, position, wording, landing kind, targets (each resolved against the body), dropped reason and
whether its number repeats.

The importable API is what later subcommands build on:
    parse_decisions(body)          -> [DecisionEntry]   ([] when the section is absent, empty or only a settled sentence)
    has_decisions_section(body)    -> bool
    resolve_targets(body, targets) -> [Resolution]

Entry grammar: one top-level `- ` bullet per decision, `- **D<n>.** <wording> → <landing>`, with the literal
arrow. Lines indented under the bullet, or following it with no blank line, wrap the entry; a nested sub-bullet
and everything after it belongs to no entry's wording or landing. The landing is the text after the leftmost
arrow whose right side has a known shape, so an arrow inside the wording stays in it and an arrow inside a Dropped
reason (free text, even one ending in a criterion id) stays in the reason. Landing shapes: criterion ids (`AC1, AC3`), sections written with the `## ` marker (`## Constraints`),
or `Dropped` with an optional ` — reason`. Anything else, and an entry with no arrow, is kind `none`. An entry
with no `D<n>` (or one whose number has more than nine digits) is keyed `#<position>`.

Resolution: a criterion id is found when `## Acceptance Criteria` declares it (exact id, so AC1 is not found
inside AC10); a heading target is found when the spec has that `## ` heading outside fenced code and HTML
comments, matched case-insensitively. A heading, or the criteria heading, the spec repeats is `ambiguous` for
the entries that name it; it never aborts the parse. Only a repeated `## Decisions` heading does, since the
list is then not uniquely determined.

Exit codes:
    0  parsed.
    2  could not read — `reason-code:` empty-stdin, non-utf8-stdin, stdin-too-large, or
       duplicate-decisions-heading (a second unmasked `## Decisions` heading).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from covers_gate import DuplicateHeadingError, parse_criteria  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, read_stdin  # noqa: E402
from markdown_section import has_section, section_range, split_body  # noqa: E402

_DECISIONS_HEADING = "## Decisions"
_DUPLICATE_DECISIONS_CODE = "duplicate-decisions-heading"
_DUPLICATE_HEADING_CODE = "duplicate-heading"

CRITERIA = "criteria"
SECTION = "section"
DROPPED = "dropped"
NONE = "none"

FOUND = "found"
ABSENT = "absent"
AMBIGUOUS = "ambiguous"

_ARROW = "→"
_TOP_BULLET_RE = re.compile(r"^-\s+(?P<rest>.*)$")
_NUMBER_RE = re.compile(r"^\*\*D(?P<n>[1-9][0-9]{0,8})\.\*\*\s*")
_CRITERIA_LANDING_RE = re.compile(r"\AAC[0-9]+(?:,\s*AC[0-9]+)*\Z")
_SECTION_SPLIT_RE = re.compile(r",\s*(?=## )")
_SECTION_TARGET_RE = re.compile(r"\A## [^\s,].*\Z")
_DROPPED_RE = re.compile(r"\ADropped(?:\s*—\s*(?P<reason>.*))?\Z", re.DOTALL)


@dataclass
class DecisionEntry:
    key: str
    number: int | None
    position: int
    wording: str
    kind: str
    targets: list[str] = field(default_factory=list)
    dropped_reason: str | None = None
    duplicate: bool = False


@dataclass(frozen=True)
class Resolution:
    target: str
    status: str


def _parse_landing(text: str) -> tuple[str, list[str], str | None] | None:
    text = text.strip()
    if _CRITERIA_LANDING_RE.match(text):
        return CRITERIA, re.findall(r"AC[0-9]+", text), None
    parts = _SECTION_SPLIT_RE.split(text)
    if all(_SECTION_TARGET_RE.match(p.strip()) for p in parts):
        return SECTION, [p.strip() for p in parts], None
    m = _DROPPED_RE.match(text)
    if m:
        return DROPPED, [], (m.group("reason") or "").strip()
    return None


def _split_entry(text: str) -> tuple[str, str, list[str], str | None]:
    """(wording, kind, targets, dropped reason) of one entry's joined text, split at the landing arrow."""
    positions = [i for i, c in enumerate(text) if c == _ARROW]
    for i in positions:
        landing = _parse_landing(text[i + 1:])
        if landing is not None:
            kind, targets, reason = landing
            return text[:i].strip(), kind, targets, reason
    return text.strip(), NONE, [], None


def _entry_blocks(lines: list[str], masked: list[bool]) -> list[str]:
    blocks: list[list[str]] = []
    open_block: list[str] | None = None
    for line, hidden in zip(lines, masked):
        if hidden:
            continue
        if _TOP_BULLET_RE.match(line):
            open_block = [_TOP_BULLET_RE.match(line).group("rest")]
            blocks.append(open_block)
            continue
        if open_block is None:
            continue
        if not line.strip():
            open_block = None
            continue
        if line[:1] in (" ", "\t") and line.lstrip().startswith("- "):
            open_block = None
            continue
        open_block.append(line.strip())
    return [" ".join(b) for b in blocks]


def parse_decisions(body: str) -> list[DecisionEntry]:
    """The entries of the spec's single `## Decisions` section. Raises DuplicateHeadingError for a second heading."""
    lines, masked = split_body(body)
    located = section_range(lines, masked, _DECISIONS_HEADING, _DUPLICATE_DECISIONS_CODE)
    if located is None:
        return []
    start, end = located
    entries: list[DecisionEntry] = []
    for position, text in enumerate(_entry_blocks(lines[start + 1:end], masked[start + 1:end]), start=1):
        m = _NUMBER_RE.match(text)
        number = int(m.group("n")) if m else None
        wording, kind, targets, reason = _split_entry(text[m.end():] if m else text)
        entries.append(
            DecisionEntry(
                key=f"D{number}" if number is not None else f"#{position}",
                number=number,
                position=position,
                wording=wording,
                kind=kind,
                targets=targets,
                dropped_reason=reason,
            )
        )
    seen = [e.number for e in entries if e.number is not None]
    for e in entries:
        e.duplicate = e.number is not None and seen.count(e.number) > 1
    return entries


def has_decisions_section(body: str) -> bool:
    return has_section(body, _DECISIONS_HEADING, _DUPLICATE_DECISIONS_CODE)


def resolve_targets(body: str, targets: list[str]) -> list[Resolution]:
    """For each target, whether the spec has it: a criterion id or a `## ` heading."""
    lines, masked = split_body(body)
    criteria: set[str] | None = None
    criteria_ambiguous = False
    loaded = False
    out: list[Resolution] = []
    for target in targets:
        if target.startswith("## "):
            try:
                found = section_range(lines, masked, target, _DUPLICATE_HEADING_CODE) is not None
                status = FOUND if found else ABSENT
            except DuplicateHeadingError:
                status = AMBIGUOUS
        else:
            if not loaded:
                loaded = True
                try:
                    criteria = set(parse_criteria(body))
                except DuplicateHeadingError:
                    criteria_ambiguous = True
                except ValueError:
                    criteria = set()
            if criteria_ambiguous:
                status = AMBIGUOUS
            else:
                status = FOUND if target in (criteria or set()) else ABSENT
        out.append(Resolution(target, status))
    return out


def _entry_json(body: str, e: DecisionEntry) -> dict:
    return {
        "key": e.key,
        "number": e.number,
        "position": e.position,
        "wording": e.wording,
        "kind": e.kind,
        "targets": [{"target": r.target, "status": r.status} for r in resolve_targets(body, e.targets)],
        "dropped-reason": e.dropped_reason,
        "duplicate": e.duplicate,
    }


def _cmd_parse(_args: argparse.Namespace) -> int:
    body = read_stdin()
    try:
        entries = parse_decisions(body)
    except DuplicateHeadingError as e:
        raise Refusal(str(e), e.reason_code, 2)
    print(
        json.dumps(
            {"has-section": has_decisions_section(body), "entries": [_entry_json(body, e) for e in entries]},
            ensure_ascii=False,
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="decisions-gate", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("parse", help="print the Decisions entries of a spec body on stdin, with resolved landings")
    args = parser.parse_args(argv)
    try:
        return {"parse": _cmd_parse}[args.command](args)
    except Refusal as r:
        return emit_refusal("decisions-gate", r)


if __name__ == "__main__":
    sys.exit(main())
