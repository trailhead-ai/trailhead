#!/usr/bin/env python3
"""The single parser for a spec's `## Follow-ups` section.

A spec body with no `## Follow-ups` heading reads as zero entries. The
section runs from its heading to the next unmasked ATX heading of any level
(or the end of the document), the same extent lore exempts from a ready
spec's body freeze. Fenced code blocks and HTML comments inside it are
masked with the shared `covers_gate` masker; any other non-blank line that is
not part of an entry is an error, never silently skipped.

Entry grammar:

    ## Follow-ups

    - **F3.** Short title
      - status: open | folded into task/<id> | done by task/<id> | dropped: <reason>
      - what: one line saying what is wrong
      - where: `path/a.py`, `path/b.py`
      - found: where it was found
      - from: task/<id>            (optional)
      - verdict: keep | drop: <reason> | merge into F<n>: <reason>
                 | kept by operator | restored by operator
                                   (optional, repeatable: document order is
                                   history and the last line governs; none
                                   reads as unchecked. A merge target must be
                                   another entry of this section; a reason is
                                   one line of at most 500 characters with no
                                   control character and may contain colons)
      - severity: critical | high | medium | low | informational   (optional, once)
      - category: authentication | authorization | injection | secrets
                  | data exposure | integrity | availability | other  (optional, once)
      - stage: prove | use | harden   (optional, once: the stage of the feature the
                                   entry matters at; see found_work's expire-stale)
      - since: YYYY-MM-DD         (optional, once: a real calendar date, the day
                                   the entry's staleness clock started; any
                                   other value is `malformed-since`)

Public API:
    parse_followups(body) -> list[Entry]   entries in document order
    excise_section(body) -> str            the body without the section
    has_section(body) -> bool              whether the section heading is present
    section_is_last(body) -> bool          whether only blank lines follow the section
    compose_entry(id, title, what, where, found, severity=None, category=None, since=None, stage=None) -> str
                                           one `status: open` entry in the grammar
                                           above, the only place it is written;
                                           raises FollowupsError when parsing
                                           the result would not read back the
                                           same fields (a line break in a field,
                                           an empty field, a bad id or path, a
                                           verdict reason that renders blank); severity, category,
                                           since and stage are written as their own lines
                                           only when given
    append_entry(body, entry_text) -> str  the body with the entry added: the
                                           section is created at the end when
                                           absent, otherwise the entry lands
                                           after the section's last non-blank
                                           line (a section that is not last
                                           stays where it is); everything
                                           outside the section is unchanged
    FollowupsError                         a grammar violation; carries a
                                           stable `reason_code`
    DuplicateHeadingError                  a second unmasked heading (re-exported
                                           from `covers_gate`)
"""

from __future__ import annotations

import re
import sys
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from functools import partial
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import markdown_section  # noqa: E402
from spec_stage import STAGES  # noqa: E402
from covers_gate import DuplicateHeadingError  # noqa: E402,F401  (re-exported: followups.DuplicateHeadingError)

HEADING = "## Follow-ups"
DUPLICATE_HEADING_REASON_CODE = "duplicate-followups-heading"

MALFORMED_ENTRY = "malformed-entry"
MALFORMED_TASK_ID = "malformed-task-id"
PATH_OUTSIDE_REPOSITORY = "path-outside-repository"
DROP_WITHOUT_REASON = "drop-without-reason"
MALFORMED_SINCE = "malformed-since"

_ENTRY_RE = re.compile(r"^- \*\*(F[1-9][0-9]*)\.\*\* (\S.*)$")
_ENTRY_START_RE = re.compile(r"^- ")
_FIELD_RE = re.compile(r"^ {2,}- ([a-z]+):(.*)$")
_ECHO_MAX = 120


def _echo(text: str) -> str:
    """Bounded repr of vault text for a reason line."""
    r = repr(text)
    return r if len(r) <= _ECHO_MAX else r[:_ECHO_MAX] + "..."


_TASK_ID_RE = re.compile(r"^task/[A-Za-z0-9._-]+$")
_PATH_CHARS_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_WHERE_RE = re.compile(r"^`[^`]*`(?:, `[^`]*`)*$")
_REQUIRED_FIELDS = ("status", "what", "where", "found")
_ALLOWED_FIELDS = (*_REQUIRED_FIELDS, "from", "verdict", "severity", "category", "since", "stage")
_SINCE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
SEVERITIES = ("critical", "high", "medium", "low", "informational")
URGENT_SEVERITIES = ("critical", "high", "medium")
CATEGORIES = (
    "authentication", "authorization", "injection", "secrets",
    "data exposure", "integrity", "availability", "other",
)
_VERDICT_FORMS = (
    "keep", "drop: <reason>", "merge into F<n>: <reason>", "kept by operator", "restored by operator",
)
REASON_MAX = 500
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_CONTROL_UNICODE_CATEGORIES = frozenset({"Cf", "Zl", "Zp"})
_BLANK_RENDERING = frozenset(
    {0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800, 0x17B4, 0x17B5, 0x2D7F, 0x16FE4}
    | set(range(0x180B, 0x1810))
    | set(range(0xFE00, 0xFE10))
    | set(range(0xE0100, 0xE01F0))
)


def _is_blank_rendering(ch: str) -> bool:
    return ord(ch) in _BLANK_RENDERING or (ch != " " and unicodedata.category(ch) == "Zs")


_MERGE_TARGET_RE = re.compile(r"^F[1-9][0-9]*$")


class FollowupsError(ValueError):
    """A grammar violation in the section. `reason_code` is stable; the
    message names the entry id or the section and the one-line fix."""

    def __init__(self, message: str, reason_code: str):
        self.reason_code = reason_code
        super().__init__(message)


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    status_kind: str  # "open" | "folded" | "done" | "dropped"
    status_detail: str | None  # "task/<id>" for folded/done, the reason for dropped
    what: str
    where: tuple[str, ...]
    found: str
    from_: str | None
    verdicts: tuple[tuple[str, str | None], ...] = ()  # (kind, detail) in document order
    severity: str | None = None
    category: str | None = None
    since: date | None = None  # the day the entry's staleness clock started; None when it carries no since line
    stage: str | None = None  # the feature stage the entry matters at (one of STAGES); None when untagged

    @property
    def governing_verdict(self) -> tuple[str, str | None] | None:
        """The last verdict line; None means the entry is unchecked."""
        return self.verdicts[-1] if self.verdicts else None

    @property
    def awaits_operator(self) -> bool:
        """An open entry whose governing verdict is a checker drop or merge: the operator has not answered it."""
        v = self.governing_verdict
        return self.status_kind == "open" and v is not None and v[0] in ("drop", "merge")


excise_section = partial(
    markdown_section.excise_section, heading=HEADING, duplicate_code=DUPLICATE_HEADING_REASON_CODE
)
has_section = partial(
    markdown_section.has_section, heading=HEADING, duplicate_code=DUPLICATE_HEADING_REASON_CODE
)
section_is_last = partial(
    markdown_section.section_is_last, heading=HEADING, duplicate_code=DUPLICATE_HEADING_REASON_CODE
)


def _check_task_id(value: str, entry_id: str, field: str) -> None:
    if not _TASK_ID_RE.match(value):
        raise FollowupsError(
            f"entry {entry_id}: {field} target {_echo(value)} is not a task id — "
            "write it as task/<id> using only letters, digits, '.', '_' and '-'",
            MALFORMED_TASK_ID,
        )


def _parse_status(value: str, entry_id: str) -> tuple[str, str | None]:
    if value == "open":
        return "open", None
    for prefix, kind in (("folded into ", "folded"), ("done by ", "done")):
        if value.startswith(prefix):
            target = value[len(prefix):]
            _check_task_id(target, entry_id, "status")
            return kind, target
    if value == "dropped" or value.startswith("dropped:"):
        reason = value[len("dropped:"):].strip() if value != "dropped" else ""
        if not reason:
            raise FollowupsError(
                f"entry {entry_id}: dropped without a reason — "
                "write 'dropped: <why it will not be done>'",
                DROP_WITHOUT_REASON,
            )
        return "dropped", reason
    raise FollowupsError(
        f"entry {entry_id}: status {_echo(value)} is not recognised — use "
        "'open', 'folded into task/<id>', 'done by task/<id>' or "
        "'dropped: <reason>'",
        MALFORMED_ENTRY,
    )


def _parse_verdict(value: str, entry_id: str) -> tuple[str, str | None]:
    """(kind, detail): kind is keep | drop | merge | kept by operator | restored by operator;
    detail is the reason for drop, "F<n>: <reason>" for merge, None otherwise."""
    if value in ("keep", "kept by operator", "restored by operator"):
        return value, None
    kind = reason = target = None
    if value == "drop" or value.startswith("drop:"):
        kind, reason = "drop", value[len("drop:"):]
    elif value.startswith("merge into "):
        target, colon, rest = value[len("merge into "):].partition(":")
        if colon and _MERGE_TARGET_RE.match(target):
            kind, reason = "merge", rest
    if kind is not None:
        check_reason(reason, entry_id)
        reason = reason.strip()
    if kind is None or not reason:
        raise FollowupsError(
            f"entry {entry_id}: verdict {_echo(value)} is not recognised — use one of "
            + ", ".join(f"'{f}'" for f in _VERDICT_FORMS)
            + (", each drop and merge with a reason" if kind else ""),
            MALFORMED_ENTRY,
        )
    return kind, f"{target}: {reason}" if kind == "merge" else reason


def reason_is_blank(reason: str) -> bool:
    """Whether `reason` renders as nothing: empty, whitespace, or only blank-rendering characters."""
    return all(ch.isspace() or _is_blank_rendering(ch) for ch in reason)


def check_reason(reason: str, entry_id: str) -> None:
    """Raise FollowupsError (malformed-entry) unless `reason` is one line of at most 500 characters with no control
    or blank-rendering character. Verdict reasons are checked with it on read; a writer checks every reason it
    composes (verdict reasons and `dropped:` status reasons) with it before writing."""
    blank = next((ch for ch in reason if _is_blank_rendering(ch)), None)
    if blank is not None:
        raise FollowupsError(
            f"entry {entry_id}: a reason must not hold a character that renders blank "
            f"(U+{ord(blank):04X}); use plain spaces and visible characters",
            MALFORMED_ENTRY,
        )
    if (
        len(reason.strip()) > REASON_MAX
        or _CONTROL_RE.search(reason)
        or any(unicodedata.category(ch) in _CONTROL_UNICODE_CATEGORIES for ch in reason)
    ):
        raise FollowupsError(
            f"entry {entry_id}: a reason must be one line of at most {REASON_MAX} "
            "characters with no control character",
            MALFORMED_ENTRY,
        )


def _check_closed_set(key: str, value: str, allowed: tuple[str, ...], entry_id: str) -> None:
    if value not in allowed:
        raise FollowupsError(
            f"entry {entry_id}: {key} {_echo(value)} is not recognised — use one of "
            + ", ".join(f"'{a}'" for a in allowed),
            MALFORMED_ENTRY,
        )


def _check_merge_targets(entries: list[Entry]) -> None:
    ids = {e.id for e in entries}
    for e in entries:
        for kind, detail in e.verdicts:
            if kind != "merge":
                continue
            target = detail.partition(":")[0]
            if target == e.id or target not in ids:
                raise FollowupsError(
                    f"entry {e.id}: merge target {target} must be another entry of the "
                    f"'{HEADING}' section",
                    MALFORMED_ENTRY,
                )


def _parse_since(value: str, entry_id: str) -> date:
    if _SINCE_RE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise FollowupsError(
        f"entry {entry_id}: since {_echo(value)} is not a calendar date — write it as YYYY-MM-DD",
        MALFORMED_SINCE,
    )


def _check_path(path: str, entry_id: str) -> None:
    bad = (
        path.startswith("-")
        or any(s in ("", ".", "..") for s in path.split("/"))
        or not _PATH_CHARS_RE.match(path)
    )
    if bad:
        raise FollowupsError(
            f"entry {entry_id}: where path {_echo(path)} is not repository-relative — "
            "use a relative path of letters, digits, '.', '_', '-' and '/', "
            "with no '.', '..' or empty segment and no leading '-'",
            PATH_OUTSIDE_REPOSITORY,
        )


def _build_entry(
    entry_id: str, title: str, fields: dict[str, str], verdict_lines: Sequence[str] = ()
) -> Entry:
    for key in _REQUIRED_FIELDS:
        if key not in fields:
            raise FollowupsError(
                f"entry {entry_id}: missing the '{key}:' line — add "
                f"'  - {key}: ...' under the entry",
                MALFORMED_ENTRY,
            )
    for key in ("what", "found"):
        if not fields[key]:
            raise FollowupsError(
                f"entry {entry_id}: the '{key}:' line is empty — say it in one line",
                MALFORMED_ENTRY,
            )
    kind, detail = _parse_status(fields["status"], entry_id)
    if not _WHERE_RE.match(fields["where"]):
        raise FollowupsError(
            f"entry {entry_id}: where must be backticked paths separated by "
            "', ' — write it as `path/a.py`, `path/b.py`",
            MALFORMED_ENTRY,
        )
    paths = tuple(p[1:-1] for p in fields["where"].split(", "))
    for path in paths:
        _check_path(path, entry_id)
    origin = fields.get("from")
    if origin is not None:
        _check_task_id(origin, entry_id, "from")
    verdicts = tuple(_parse_verdict(v, entry_id) for v in verdict_lines)
    severity = fields.get("severity")
    if severity is not None:
        _check_closed_set("severity", severity, SEVERITIES, entry_id)
    category = fields.get("category")
    if category is not None:
        _check_closed_set("category", category, CATEGORIES, entry_id)
    stage = fields.get("stage")
    if stage is not None:
        _check_closed_set("stage", stage, STAGES, entry_id)
    since = fields.get("since")
    return Entry(
        entry_id, title, kind, detail, fields["what"], paths, fields["found"], origin, verdicts, severity, category,
        None if since is None else _parse_since(since, entry_id), stage,
    )


def parse_followups(body: str) -> list[Entry]:
    """Entries of the `## Follow-ups` section in document order; none when the
    section is absent. Raises FollowupsError on a grammar violation and
    DuplicateHeadingError on a second unmasked heading."""
    lines, masked = markdown_section.split_body(body)
    located = markdown_section.section_range(lines, masked, HEADING, DUPLICATE_HEADING_REASON_CODE)
    if located is None:
        return []
    start, end = located
    entries: list[Entry] = []
    current: tuple[str, str] | None = None
    fields: dict[str, str] = {}
    verdict_lines: list[str] = []

    for i in range(start + 1, end):
        if masked[i] or not lines[i].strip():
            continue
        line = lines[i]
        if _ENTRY_START_RE.match(line):
            m = _ENTRY_RE.match(line)
            if not m:
                raise FollowupsError(
                    f"section '{HEADING}' line {i + 1}: entry line {_echo(line)} is "
                    "malformed — start it '- **F<n>.** Title'",
                    MALFORMED_ENTRY,
                )
            if current is not None:
                entries.append(_build_entry(current[0], current[1], fields, verdict_lines))
            current, fields, verdict_lines = (m.group(1), m.group(2).strip()), {}, []
            continue
        m = _FIELD_RE.match(line)
        if current is None or not m or m.group(1) not in _ALLOWED_FIELDS:
            raise FollowupsError(
                f"section '{HEADING}' line {i + 1}: {_echo(line)} is not part of an "
                "entry — keep only entries here, each field as '  - key: value'",
                MALFORMED_ENTRY,
            )
        key = m.group(1)
        if key == "verdict":
            verdict_lines.append(m.group(2).strip(" \t"))
            continue
        if key in fields:
            raise FollowupsError(
                f"entry {current[0]}: '{key}:' appears twice — keep one",
                MALFORMED_ENTRY,
            )
        fields[key] = m.group(2).strip(" \t")
    if current is not None:
        entries.append(_build_entry(current[0], current[1], fields, verdict_lines))
    _check_merge_targets(entries)
    return entries


def compose_entry(
    entry_id: str,
    title: str,
    what: str,
    where: Sequence[str],
    found: str,
    severity: str | None = None,
    category: str | None = None,
    verdicts: Sequence[tuple[str, str | None]] = (),
    since: date | None = None,
    stage: str | None = None,
) -> str:
    """One `status: open` entry in the section grammar, no trailing newline. `since`, when given, is written right
    after the status line. `verdicts` are (kind, detail) pairs as the parser yields them (`("keep", None)`,
    `("drop", reason)`, `("kept by operator", None)`), written after severity and category in the order given.

    The text is parsed back before it is returned; any input the parser would
    read differently (or reject) raises FollowupsError instead of producing
    an entry that is not the one asked for."""
    lines = [
        f"- **{entry_id}.** {title}",
        "  - status: open",
        *([f"  - since: {since.isoformat()}"] if since is not None else []),
        f"  - what: {what}",
        "  - where: " + ", ".join(f"`{w}`" for w in where),
        f"  - found: {found}",
    ]
    if severity is not None:
        lines.append(f"  - severity: {severity}")
    if category is not None:
        lines.append(f"  - category: {category}")
    if stage is not None:
        lines.append(f"  - stage: {stage}")
    for kind, detail in verdicts:
        lines.append("  - verdict: " + {"drop": f"drop: {detail}"}.get(kind, kind))
    text = "\n".join(lines)
    expected = (entry_id, title, what, tuple(where), found, severity, category, tuple(verdicts), since, stage)
    parsed = parse_followups(f"{HEADING}\n\n{text}\n")
    if (
        len(parsed) != 1
        or (
            parsed[0].id, parsed[0].title, parsed[0].what, parsed[0].where, parsed[0].found,
            parsed[0].severity, parsed[0].category, parsed[0].verdicts, parsed[0].since, parsed[0].stage,
        )
        != expected
    ):
        raise FollowupsError(
            f"entry {entry_id}: the fields do not read back as written — keep each "
            "field to one line with no leading or trailing space",
            MALFORMED_ENTRY,
        )
    return text


def append_entry(body: str, entry_text: str) -> str:
    """`body` with `entry_text` added to the `## Follow-ups` section."""
    lines, masked = markdown_section.split_body(body)
    located = markdown_section.section_range(lines, masked, HEADING, DUPLICATE_HEADING_REASON_CODE)
    if located is None:
        return body.rstrip("\n") + "\n\n" + HEADING + "\n\n" + entry_text + "\n"
    end = located[1]
    while end > located[0] + 1 and not lines[end - 1].strip():
        end -= 1
    return "\n".join([*lines[:end], entry_text, *lines[end:]])
