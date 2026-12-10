#!/usr/bin/env python3
"""Decisions gate — reads a spec's `## Decisions` list and says whether each landing exists in the spec.

Usage:
    lore record show spec/<name> | decisions_gate.py parse
    lore record show spec/<name> --json | decisions_gate.py parse --record-json

The spec body arrives on stdin. `parse` prints one JSON document: `has-section` and `entries`, each entry with
its key, number, position, wording, landing kind, targets (each resolved against the body), dropped reason and
whether its number repeats.

The importable API is what later subcommands build on:
    parse_decisions(body)          -> [DecisionEntry]   ([] when the section is absent, empty or only a settled sentence)
    has_decisions_section(body)    -> bool
    read_gate_input(record_json, need_created_at) -> (body, created_at or None)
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

Input: plain stdin is the body. With `--record-json`, stdin is the `lore record show --json` envelope: the body is its
`body` string and the date is its `sidecar` `created-at`, parsed to a timezone-aware datetime (a `Z` suffix and a
numeric offset both parse; a value with no offset does not). `read_gate_input` returns `(body, created_at)`, with
`created_at` None for plain stdin. The date is demanded only where `need_created_at(body)` is true (the `parse`
command needs it when the spec has no `## Decisions` section); elsewhere a missing or bad one is not an error.

`check` prints one line per finding, `decision-finding: <Critical|Important> <key> <code> <targets>` (key `-` for a
spec-level finding, targets `;`-separated or `-`; codes no-landing, landing-unresolved, landing-ambiguous,
dropped-no-reason, duplicate-number, no-number, missing-list), never any decision wording; or `decisions-check: ok`;
or, for a spec older than DECISIONS_LIST_CUTOFF with no section, `decisions-check: skipped
spec-predates-decision-list cutoff=<date>`. Findings exit 0. While the cutoff is its placeholder (None) a spec with
no section exits 2, reason-code decisions-cutoff-unset.

Exit codes:
    0  parsed, or checked.
    2  could not read — `reason-code:` empty-stdin, non-utf8-stdin, stdin-too-large, or
       duplicate-decisions-heading (a second unmasked `## Decisions` heading), or, with `--record-json`,
       malformed-record-json (not a JSON object), missing-record-body (no string `body`), missing-created-at
       and unparseable-created-at (each only where a date is needed).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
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

DECISIONS_LIST_CUTOFF: datetime | None = None
"""The instant this change shipped: a spec created before it with no `## Decisions` section is skipped, one
created at or after it is owed a list. None is the placeholder; edit it at merge to a timezone-aware UTC instant."""

_NO_CUTOFF_CODE = "decisions-cutoff-unset"
_FINDING_PREFIX = "decision-finding:"
_ALL_CLEAR = "decisions-check: ok"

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


def _parse_created_at(record: dict) -> datetime:
    sidecar = record.get("sidecar")
    value = sidecar.get("created-at") if isinstance(sidecar, dict) else None
    if value is None or value == "":
        raise Refusal("the record envelope has no sidecar 'created-at'", "missing-created-at", 2)
    try:
        if not isinstance(value, str):
            raise ValueError(value)
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            raise ValueError(value)
    except ValueError:
        raise Refusal(
            "the record envelope's sidecar 'created-at' is not a timestamp with a Z or numeric offset",
            "unparseable-created-at",
            2,
        )
    return parsed


def read_gate_input(
    record_json: bool = False, need_created_at: Callable[[str], bool] | None = None
) -> tuple[str, datetime | None]:
    """(body, created-at) from stdin: the plain body, or with `record_json` the `lore record show --json` envelope.
    The date is None for plain stdin, and for an envelope when `need_created_at(body)` is false or absent."""
    text = read_stdin()
    if not record_json:
        return text, None
    try:
        record = json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        raise Refusal(
            "stdin is not JSON — pass the output of 'lore record show spec/<n> --json'", "malformed-record-json", 2
        )
    if not isinstance(record, dict):
        raise Refusal("the record envelope is not a JSON object", "malformed-record-json", 2)
    body = record.get("body")
    if not isinstance(body, str):
        raise Refusal("the record envelope has no string 'body'", "missing-record-body", 2)
    if need_created_at is None or not need_created_at(body):
        return body, None
    return body, _parse_created_at(record)


def _lacks_decisions_section(body: str) -> bool:
    try:
        return not has_decisions_section(body)
    except DuplicateHeadingError:
        return False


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


def _cmd_parse(args: argparse.Namespace) -> int:
    body, _created_at = read_gate_input(args.record_json, _lacks_decisions_section)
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


def _finding(severity: str, key: str, code: str, targets: list[str]) -> str:
    return f"{_FINDING_PREFIX} {severity} {key} {code} {'; '.join(targets) if targets else '-'}"


def decision_findings(body: str) -> list[str]:
    """One line per finding, in entry order. Lines carry only the key, a fixed code and the unresolved targets."""
    entries = parse_decisions(body)
    out: list[str] = []
    reported: set[int] = set()
    for e in entries:
        if e.duplicate and e.number not in reported:
            reported.add(e.number)
            positions = [f"#{o.position}" for o in entries if o.number == e.number]
            out.append(_finding("Important", e.key, "duplicate-number", positions))
        if e.number is None:
            out.append(_finding("Important", e.key, "no-number", []))
        if e.kind == NONE:
            out.append(_finding("Critical", e.key, "no-landing", []))
        elif e.kind == DROPPED:
            if not e.dropped_reason:
                out.append(_finding("Critical", e.key, "dropped-no-reason", []))
        else:
            resolved = resolve_targets(body, e.targets)
            missing = [r.target for r in resolved if r.status == ABSENT]
            ambiguous = [r.target for r in resolved if r.status == AMBIGUOUS]
            if missing:
                out.append(_finding("Critical", e.key, "landing-unresolved", missing))
            if ambiguous:
                out.append(_finding("Critical", e.key, "landing-ambiguous", ambiguous))
    return out


def _cmd_check(args: argparse.Namespace) -> int:
    def needs_date(body: str) -> bool:
        return DECISIONS_LIST_CUTOFF is not None and _lacks_decisions_section(body)

    body, created_at = read_gate_input(args.record_json, needs_date)
    try:
        has_section = has_decisions_section(body)
        findings = decision_findings(body) if has_section else []
    except DuplicateHeadingError as e:
        raise Refusal(str(e), e.reason_code, 2)
    if not has_section:
        if DECISIONS_LIST_CUTOFF is None:
            raise Refusal(
                "the decision-list cutoff is still its placeholder, so a spec with no Decisions section cannot be "
                "placed before or after it",
                _NO_CUTOFF_CODE,
                2,
            )
        if created_at is None:
            raise Refusal(
                "a spec with no Decisions section needs its creation time: pass --record-json with the "
                "'lore record show spec/<n> --json' envelope",
                "missing-created-at",
                2,
            )
        if created_at >= DECISIONS_LIST_CUTOFF:
            findings = [_finding("Critical", "-", "missing-list", [])]
        else:
            cutoff_date = DECISIONS_LIST_CUTOFF.astimezone(timezone.utc).date().isoformat()
            findings = [f"decisions-check: skipped spec-predates-decision-list cutoff={cutoff_date}"]
    print("\n".join(findings) if findings else _ALL_CLEAR)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="decisions-gate", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    parse = sub.add_parser("parse", help="print the Decisions entries of a spec body on stdin, with resolved landings")
    parse.add_argument("--record-json", action="store_true", help="stdin is the `lore record show --json` envelope")
    check = sub.add_parser("check", help="print one finding line per decision whose landing is missing or unsound")
    check.add_argument("--record-json", action="store_true", help="stdin is the `lore record show --json` envelope")
    args = parser.parse_args(argv)
    try:
        return {"parse": _cmd_parse, "check": _cmd_check}[args.command](args)
    except Refusal as r:
        return emit_refusal("decisions-gate", r)


if __name__ == "__main__":
    sys.exit(main())
