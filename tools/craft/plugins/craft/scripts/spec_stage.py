#!/usr/bin/env python3
"""Read a spec's stage: how complete its feature's current version must be.

A spec's `## Stage` section names the feature's current stage and the day that stage started:

    ## Stage

    - Current: Prove — <one-line reason>
    - Since: YYYY-MM-DD
    - First version: <the crudest version that proves the idea>
    - Skips: <what that version leaves out>
    - Shortcuts:
      - <a shortcut taken, written down so a later stage starts from it>

Only `Current:` and `Since:` are read here; the rest is for the reader of the spec. The stages, in order,
are prove, use and harden, matched case-insensitively. Each acceptance criterion carries the stage it is
needed at as a trailer beside its verification trailer: `*Stage: Use.*`.

Public API:
    STAGES                          ("prove", "use", "harden"), in order
    read_stage(body) -> Stage | None
                                    None when the spec has no `## Stage` section (a spec written before
                                    stages, read as it always was); StageError on a malformed one
    criterion_stages(body) -> dict  {ACn: stage or None} for every `**ACn.**` criterion; StageError
                                    criteria-absent when the body has no `## Acceptance Criteria` section
    is_later(stage, current) -> bool
                                    whether `stage` comes after `current`
    as_input(body) -> dict | None   {current, since} as the review inputs carry it (since as YYYY-MM-DD), or
                                    None for a spec with no `## Stage` section; StageError as read_stage
    StageError                      carries a stable `reason_code`

CLI, the certify step brainstorm runs on a drafted spec before it is written:

    spec_stage.py check < body

Exit 0 prints `stage: <stage> since <YYYY-MM-DD>`. Exit 2 prints `reason-code: <code>` on stderr, one of
section-absent, criteria-absent, duplicate-section, malformed-current, invalid-stage, malformed-since,
invalid-criterion-stage, duplicate-criterion-stage, criterion-untagged (naming every untagged criterion),
empty-stdin, invalid-utf8-stdin.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import covers_gate  # noqa: E402
import markdown_section  # noqa: E402

STAGES = ("prove", "use", "harden")

_HEADING = "## Stage"
_CURRENT_RE = re.compile(r"^-\s+Current:\s*([A-Za-z]+)\b", re.IGNORECASE)
_SINCE_RE = re.compile(r"^-\s+Since:\s*(\S*)\s*$", re.IGNORECASE)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TAG_RE = re.compile(r"\*\s*Stage:\s*([^*]*?)\.?\s*\*", re.IGNORECASE)


class StageError(ValueError):
    def __init__(self, reason_code: str, message: str = "") -> None:
        super().__init__(message or reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True)
class Stage:
    current: str
    since: date


def _section_lines(body: str) -> list[str] | None:
    lines, masked = markdown_section.split_body(body)
    try:
        found = markdown_section.section_range(lines, masked, _HEADING, "duplicate-section")
    except covers_gate.DuplicateHeadingError as err:
        raise StageError("duplicate-section", str(err)) from err
    if found is None:
        return None
    start, end = found
    return [line for line, hidden in zip(lines[start + 1:end], masked[start + 1:end]) if not hidden]


def _stage_word(word: str, code: str) -> str:
    stage = word.strip().lower()
    if stage not in STAGES:
        raise StageError(code, f"{word.strip()!r} is not one of {', '.join(STAGES)}")
    return stage


def read_stage(body: str) -> Stage | None:
    lines = _section_lines(body)
    if lines is None:
        return None
    currents = [m.group(1) for m in map(_CURRENT_RE.match, lines) if m]
    if len(currents) != 1:
        raise StageError("malformed-current", "the Stage section needs exactly one '- Current: <stage>' line")
    current = _stage_word(currents[0], "invalid-stage")
    sinces = [m.group(1) for m in map(_SINCE_RE.match, lines) if m]
    if len(sinces) != 1 or not _DATE_RE.match(sinces[0]):
        raise StageError("malformed-since", "the Stage section needs exactly one '- Since: YYYY-MM-DD' line")
    try:
        since = date.fromisoformat(sinces[0])
    except ValueError as err:
        raise StageError("malformed-since", f"{sinces[0]!r} is not a calendar date") from err
    return Stage(current, since)


def criterion_stages(body: str) -> dict[str, str | None]:
    stages: dict[str, str | None] = {}
    try:
        entries = covers_gate.parse_criteria_with_text(body)
    except ValueError as err:
        raise StageError("criteria-absent", str(err)) from err
    for criterion, text in entries:
        if criterion is None:
            continue
        tags = _TAG_RE.findall(text)
        if len(tags) > 1:
            raise StageError("duplicate-criterion-stage", f"{criterion} carries {len(tags)} stage tags")
        stages[criterion] = _stage_word(tags[0], "invalid-criterion-stage") if tags else None
    return stages


def is_later(stage: str, current: str) -> bool:
    return STAGES.index(stage) > STAGES.index(current)


def as_input(body: str) -> dict | None:
    stage = read_stage(body)
    return None if stage is None else {"current": stage.current, "since": stage.since.isoformat()}


def _fail(code: str, message: str) -> int:
    print(f"spec_stage.py: {message}", file=sys.stderr)
    print(f"reason-code: {code}", file=sys.stderr)
    return 2


def check(raw: bytes) -> int:
    if not raw:
        return _fail("empty-stdin", "nothing on stdin")
    try:
        body = raw.decode("utf-8")
    except UnicodeDecodeError:
        return _fail("invalid-utf8-stdin", "stdin is not UTF-8")
    try:
        stage = read_stage(body)
        if stage is None:
            return _fail("section-absent", "the spec has no '## Stage' section")
        untagged = [c for c, s in criterion_stages(body).items() if s is None]
    except StageError as err:
        return _fail(err.reason_code, str(err))
    if untagged:
        return _fail("criterion-untagged", f"no '*Stage: <stage>.*' tag on {', '.join(untagged)}")
    print(f"stage: {stage.current} since {stage.since.isoformat()}")
    return 0


def main(argv: list[str]) -> int:
    if argv != ["check"]:
        print("usage: spec_stage.py check < body", file=sys.stderr)
        return 1
    return check(sys.stdin.buffer.read())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
