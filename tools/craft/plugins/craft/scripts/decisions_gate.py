#!/usr/bin/env python3
"""Decisions gate — reads a spec's `## Decisions` list and says whether each landing exists in the spec.

Usage:
    lore record show spec/<name> | decisions_gate.py parse
    lore record show spec/<name> --json | decisions_gate.py parse --record-json

The spec body arrives on stdin. `parse` prints one JSON document: `has-section` and `entries`, each entry with
its key, number, position, wording, landing kind, targets (each resolved against the body), dropped reason and
whether its number repeats.

The importable API, which `check` and `repoint` build on:
    parse_decisions(body)          -> [DecisionEntry]   ([] when the section is absent, empty or only a settled
                                                         sentence)
    has_decisions_section(body)    -> bool
    read_gate_input(record_json, need_created_at) -> (body, created_at or None)
    resolve_targets(body, targets) -> [Resolution]

Entry grammar: one top-level `- ` bullet per decision, `- **D<n>.** <wording> → <landing>`, with the literal
arrow. Lines indented under the bullet, or following it with no blank line, wrap the entry; a nested sub-bullet
and everything after it belongs to no entry's wording or landing. The landing is the text after the leftmost
arrow whose right side has a known shape, so an arrow inside the wording stays in it and an arrow inside a Dropped
reason (free text, even one ending in a criterion id) stays in the reason. Landing shapes: one or more targets,
comma-separated, each a criterion id (`AC1`) or a
section written with the `## ` marker (`## Constraints`), in any combination (kind criteria, section, or
combined), or `Dropped` with an optional ` — reason`. Anything else, and an entry with no arrow, is kind `none`.
An entry with no `D<n>` (or one whose number has more than nine digits) is keyed `#<position>`.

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

`repoint --original FILE --edited FILE [--map FILE] --out FILE` rewrites, in the edited body, the landing (the text
after the entry's landing arrow, never the wording) of each entry whose criterion the edits renumbered or moved, in
one simultaneous pass, and writes the result to --out only when it refuses nothing. A renumber is derived from a
criterion whose words are unchanged and held by exactly one criterion before and after, or whose words are gone but
recognisably reworded in one edited criterion (difflib ratio over the words, at or above _REWORD_SIMILARITY, a
single clear best
match both ways), which it follows to its new number; words shared by another criterion are underivable
(`ambiguous`), and
so is a criterion whose words are gone with no recognisable reworded match while its number now holds other words
(`rebound`, distinct from `none`, a number that no longer exists). The optional map is a JSON object, old criterion
id -> new criterion id or
`## heading` present in the edited body, and outranks the derived renumber. Files are read with the stdin cap.
Before the write
it prints one line per rewrite to stdout, `repoint-rewrite: <key> | <old landing> | <new landing> | <changes>` (changes
`AC3 -> AC4, ...`). It refuses (exit 2, reason-code landing-would-break) only a landing target that resolved in the
original and resolves to nothing, or is ambiguous, after the edits; each refused
entry is a stderr line
`repoint-refused: <key> | <old landing> | <target> -> <none|rebound|ambiguous|## heading (...)>`. A
landing already broken in the original is left as it is.

Exit codes:
    0  parsed, or checked, or repointed.
    2  could not read — `reason-code:` empty-stdin, non-utf8-stdin, stdin-too-large, or
       duplicate-decisions-heading (a second unmasked `## Decisions` heading), or, with `--record-json`,
       malformed-record-json (not a JSON object), missing-record-body (no string `body`), missing-created-at
       and unparseable-created-at (each only where a date is needed); for `repoint`, unreadable-file,
       file-too-large, non-utf8-file, empty-file, malformed-map-json, malformed-map-key, malformed-map-target,
       map-target-absent, unwritable-out and landing-would-break.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from covers_gate import DuplicateHeadingError, parse_criteria, parse_criteria_with_text  # noqa: E402
from gate_plumbing import MAX_BYTES, Refusal, clip, emit_refusal, read_stdin, safe  # noqa: E402
from markdown_section import has_section, section_range, split_body  # noqa: E402

_DECISIONS_HEADING = "## Decisions"
_DUPLICATE_DECISIONS_CODE = "duplicate-decisions-heading"
_DUPLICATE_HEADING_CODE = "duplicate-heading"

CRITERIA = "criteria"
SECTION = "section"
COMBINED = "combined"
DROPPED = "dropped"
NONE = "none"

FOUND = "found"
ABSENT = "absent"
AMBIGUOUS = "ambiguous"

DECISIONS_LIST_CUTOFF: datetime | None = datetime(2026, 12, 10, 8, 15, 16, tzinfo=timezone.utc)
"""The instant this change shipped: a spec created before it with no `## Decisions` section is skipped, one
created at or after it is owed a list. None is the placeholder; edit it at merge to a timezone-aware UTC instant."""

_NO_CUTOFF_CODE = "decisions-cutoff-unset"
_FINDING_PREFIX = "decision-finding:"
_ALL_CLEAR = "decisions-check: ok"

_ARROW = "→"
_TOP_BULLET_RE = re.compile(r"^-\s+(?P<rest>.*)$")
_NUMBER_RE = re.compile(r"^\*\*D(?P<n>[1-9][0-9]{0,8})\.\*\*\s*")
_AC_TARGET_RE = re.compile(r"\AAC[0-9]+\Z")
_TARGET_SPLIT_RE = re.compile(r",\s*(?=## |AC[0-9]+\s*(?:,|\Z))")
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
    parts = [p.strip() for p in _TARGET_SPLIT_RE.split(text)]
    criteria = [bool(_AC_TARGET_RE.match(p)) for p in parts]
    if all(c or _SECTION_TARGET_RE.match(p) for c, p in zip(criteria, parts)):
        kind = CRITERIA if all(criteria) else COMBINED if any(criteria) else SECTION
        return kind, parts, None
    m = _DROPPED_RE.match(text)
    if m:
        return DROPPED, [], (m.group("reason") or "").strip()
    return None


def _split_entry(text: str) -> tuple[str, str, list[str], str | None]:
    """(wording, kind, targets, dropped reason) of one entry's joined text, split at the landing arrow."""
    positions = [i for i, c in enumerate(text) if c == _ARROW]
    for i in positions:
        landing = _parse_landing(text[i + 1 :])
        if landing is not None:
            kind, targets, reason = landing
            return text[:i].strip(), kind, targets, reason
    return text.strip(), NONE, [], None


def _entry_line_indices(lines: list[str], masked: list[bool]) -> list[list[int]]:
    blocks: list[list[int]] = []
    open_block: list[int] | None = None
    for i, (line, hidden) in enumerate(zip(lines, masked)):
        if hidden:
            continue
        if _TOP_BULLET_RE.match(line):
            open_block = [i]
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
        open_block.append(i)
    return blocks


def _entry_text(lines: list[str], indices: list[int]) -> str:
    first, *rest = indices
    return " ".join([_TOP_BULLET_RE.match(lines[first]).group("rest"), *(lines[i].strip() for i in rest)])


def _entry_blocks(lines: list[str], masked: list[bool]) -> list[str]:
    return [_entry_text(lines, block) for block in _entry_line_indices(lines, masked)]


def parse_decisions(body: str) -> list[DecisionEntry]:
    """The entries of the spec's single `## Decisions` section. Raises DuplicateHeadingError for a second heading."""
    lines, masked = split_body(body)
    located = section_range(lines, masked, _DECISIONS_HEADING, _DUPLICATE_DECISIONS_CODE)
    if located is None:
        return []
    start, end = located
    entries: list[DecisionEntry] = []
    for position, text in enumerate(_entry_blocks(lines[start + 1 : end], masked[start + 1 : end]), start=1):
        m = _NUMBER_RE.match(text)
        number = int(m.group("n")) if m else None
        wording, kind, targets, reason = _split_entry(text[m.end() :] if m else text)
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
    shown = "; ".join(safe(clip(t)) for t in targets) if targets else "-"
    return f"{_FINDING_PREFIX} {severity} {key} {code} {shown}"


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


_AMBIGUOUS_MOVE = "\0ambiguous"
_REBOUND = "\0rebound"
_REWORD_SIMILARITY = 0.5
_WORD_RE = re.compile(r"\w+")
_VERIFIED_TRAILER_RE = re.compile(r"\s*\*Verified by:.*\Z")
_CRITERION_PREFIX_RE = re.compile(r"\A-\s+\*\*AC[0-9]+\.\*\*\s*")
_CRITERION_TARGET_IN_LANDING_RE = re.compile(r"(\A\s*|,\s*)(AC[0-9]+)(?=\s*(?:,|\Z))")
_LINE_SPLIT_RE = re.compile(r"(\r\n|\r|\n)")
_REFUSED_PREFIX = "repoint-refused:"
_REWRITE_PREFIX = "repoint-rewrite:"
_WOULD_BREAK_CODE = "landing-would-break"


def _read_file(path_str: str, what: str) -> str:
    try:
        with Path(path_str).open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise Refusal(
            f"{what} file {clip(path_str)!r} could not be read: {e.strerror or type(e).__name__}", "unreadable-file", 2
        )
    if len(raw) > MAX_BYTES:
        raise Refusal(f"{what} file exceeds the {MAX_BYTES}-byte cap", "file-too-large", 2)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise Refusal(f"{what} file is not valid UTF-8: {e}", "non-utf8-file", 2)
    if not text.strip():
        raise Refusal(f"{what} file is empty", "empty-file", 2)
    return text


def _criteria_texts(body: str) -> dict[str, str]:
    """criterion id -> its words (the bullet without its `**ACn.**` prefix, whitespace collapsed); {} with no
    section."""
    try:
        entries = parse_criteria_with_text(body)
    except DuplicateHeadingError:
        raise
    except ValueError:
        return {}
    return {
        ident: " ".join(_CRITERION_PREFIX_RE.sub("", text, count=1).split())
        for ident, text in entries
        if ident is not None
    }


def _read_map(path_str: str | None, edited: str) -> dict[str, str]:
    if path_str is None:
        return {}
    text = _read_file(path_str, "map")
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        raise Refusal("the map file is not JSON", "malformed-map-json", 2)
    if not isinstance(data, dict):
        raise Refusal("the map file is not a JSON object of old landing target to new target", "malformed-map-json", 2)
    for key, value in data.items():
        if not _AC_TARGET_RE.match(key):
            raise Refusal(f"a map key is not a criterion id: {clip(key)!r}", "malformed-map-key", 2)
        if not isinstance(value, str) or not (_AC_TARGET_RE.match(value) or _SECTION_TARGET_RE.match(value)):
            raise Refusal(
                f"the map value for {key} is neither a criterion id nor a '## ' heading", "malformed-map-target", 2
            )
        if resolve_targets(edited, [value])[0].status != FOUND:
            raise Refusal(f"the map value for {key} is not present in the edited body", "map-target-absent", 2)
    return data


def _recognised_rewordings(
    old: dict[str, str], new: dict[str, str], gone: list[str], fresh: list[str]
) -> dict[str, str]:
    """gone old id -> the fresh new id whose words are recognisably the old ones reworded: the best match at or above
    `_REWORD_SIMILARITY`, clearly ahead of the next candidate, and wanting this old id more than any other."""

    def claim(words: str) -> list[str]:
        return _WORD_RE.findall(_VERIFIED_TRAILER_RE.sub("", words).lower())

    def scores(word: str, others: list[str], pool: dict[str, str]) -> list[tuple[float, str]]:
        ranked = sorted(((SequenceMatcher(None, claim(word), claim(pool[o])).ratio(), o) for o in others), reverse=True)
        return [r for r in ranked if r[0] >= _REWORD_SIMILARITY]

    def best(ranked: list[tuple[float, str]]) -> str | None:
        return ranked[0][1] if ranked and (len(ranked) == 1 or ranked[0][0] > ranked[1][0]) else None

    out: dict[str, str] = {}
    for ident in gone:
        target = best(scores(old[ident], fresh, new))
        if target is not None and best(scores(new[target], gone, old)) == ident:
            out[ident] = target
    return out


def _derive_renumbers(original: str, edited: str) -> dict[str, str | None]:
    """old criterion id -> the id it now has: itself when it keeps its number, the new id when its words moved to
    exactly one other id or were reworded recognisably (difflib ratio over the words, at or above `_REWORD_SIMILARITY`,
    one clear best match) into one, `_AMBIGUOUS_MOVE` when its words are shared and it did not keep its number, None
    when its
    words are gone and so is its number, `_REBOUND` when its words are gone, no edited criterion is recognisably
    them, and its number now holds other words."""
    old, new = _criteria_texts(original), _criteria_texts(edited)
    old_words = set(old.values())
    new_words = set(new.values())
    gone = [i for i, w in old.items() if w not in new_words]
    fresh = [i for i, w in new.items() if w not in old_words]
    reworded = _recognised_rewordings(old, new, gone, fresh)
    out: dict[str, str | None] = {}
    for ident, words in old.items():
        same = [n for n, w in new.items() if w == words]
        if ident in same:
            out[ident] = ident
        elif len(same) == 1 and sum(1 for w in old.values() if w == words) == 1:
            out[ident] = same[0]
        elif same:
            out[ident] = _AMBIGUOUS_MOVE
        elif ident in reworded:
            out[ident] = reworded[ident]
        elif ident not in new:
            out[ident] = None
        else:
            out[ident] = _REBOUND
    return out


def _plan_entry(
    original: str, edited: str, e: DecisionEntry, derived: dict, explicit: dict
) -> tuple[list[str], list[str]]:
    """(new targets, refusal changes) for one entry's landing."""
    new_targets: list[str] = []
    broken: list[str] = []
    for t in e.targets:
        new = t
        if resolve_targets(original, [t])[0].status == FOUND:
            if t in explicit:
                new = explicit[t]
            elif derived.get(t) == _AMBIGUOUS_MOVE:
                broken.append(f"{t} -> ambiguous")
                new_targets.append(t)
                continue
            elif derived.get(t) == _REBOUND:
                broken.append(f"{t} -> rebound")
                new_targets.append(t)
                continue
            elif derived.get(t) is not None:
                new = derived[t]
            if resolve_targets(edited, [new])[0].status != FOUND:
                broken.append(f"{t} -> none")
        new_targets.append(new)
    return new_targets, broken


def _rewrite_landing(lines: list[str], indices: list[int], arrow_ordinal: int, new_for: dict[str, str]) -> None:
    """Replace the criterion targets after the entry's landing arrow in place, leaving every other character alone,
    including a criterion id inside a section heading target."""

    def repoint_ids(text: str) -> str:
        return _CRITERION_TARGET_IN_LANDING_RE.sub(lambda m: m.group(1) + new_for.get(m.group(2), m.group(2)), text)

    seen = 0
    for n, i in enumerate(indices):
        line = lines[i]
        if seen <= arrow_ordinal < seen + line.count(_ARROW):
            at = -1
            for _ in range(arrow_ordinal - seen + 1):
                at = line.index(_ARROW, at + 1)
            start = at + 1
            lines[i] = line[:start] + repoint_ids(line[start:])
            for j in indices[n + 1 :]:
                lines[j] = repoint_ids(lines[j])
            return
        seen += line.count(_ARROW)


def _cmd_repoint(args: argparse.Namespace) -> int:
    original = _read_file(args.original, "original")
    edited = _read_file(args.edited, "edited")
    explicit = _read_map(args.map, edited)
    try:
        entries = parse_decisions(edited)
        body_lines, masked = split_body(edited)
        located = section_range(body_lines, masked, _DECISIONS_HEADING, _DUPLICATE_DECISIONS_CODE)
        derived = _derive_renumbers(original, edited)
    except DuplicateHeadingError as e:
        raise Refusal(str(e), e.reason_code, 2)
    pieces = _LINE_SPLIT_RE.split(edited)
    lines = pieces[0::2]
    rewrites: list[str] = []
    refused: list[str] = []
    if located is not None:
        start, end = located
        spans = _entry_line_indices(lines[start + 1 : end], masked[start + 1 : end])
        for e, span in zip(entries, spans):
            new_targets, broken = _plan_entry(original, edited, e, derived, explicit)
            old_landing = ", ".join(e.targets)
            refused += [f"{_REFUSED_PREFIX} {e.key} | {old_landing} | {change}" for change in broken]
            if new_targets != e.targets and not broken:
                changes = ", ".join(f"{t} -> {n}" for t, n in zip(e.targets, new_targets) if t != n)
                rewrites.append(f"{_REWRITE_PREFIX} {e.key} | {old_landing} | {', '.join(new_targets)} | {changes}")
                _rewrite_landing(
                    lines, [start + 1 + i for i in span], e.wording.count(_ARROW), dict(zip(e.targets, new_targets))
                )
    if refused:
        print("\n".join(safe(clip(r, 400)) for r in refused), file=sys.stderr)
        raise Refusal("a landing that resolved before the edits would not resolve after them", _WOULD_BREAK_CODE, 2)
    if rewrites:
        print("\n".join(safe(clip(r, 400)) for r in rewrites), flush=True)
    pieces[0::2] = lines
    try:
        with Path(args.out).open("w", encoding="utf-8", newline="") as f:
            f.write("".join(pieces))
    except OSError as e:
        raise Refusal(
            f"--out file {clip(args.out)!r} could not be written: {e.strerror or type(e).__name__}", "unwritable-out", 2
        )
    return 0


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
    repoint = sub.add_parser(
        "repoint", help="rewrite the landings of an edited spec body whose criteria were renumbered or moved"
    )
    repoint.add_argument("--original", required=True, help="file holding the spec body before the edits")
    repoint.add_argument("--edited", required=True, help="file holding the spec body with the edits applied")
    repoint.add_argument(
        "--map", help="JSON file: old criterion id -> new criterion id or '## ' heading in the edited body"
    )
    repoint.add_argument("--out", required=True, help="file the repointed body is written to, only when not refused")
    args = parser.parse_args(argv)
    try:
        return {"parse": _cmd_parse, "check": _cmd_check, "repoint": _cmd_repoint}[args.command](args)
    except Refusal as r:
        return emit_refusal("decisions-gate", r)


if __name__ == "__main__":
    sys.exit(main())
