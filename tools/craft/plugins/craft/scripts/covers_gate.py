#!/usr/bin/env python3
"""Spec criteria parser and the fence and comment masker the spec gates share.

This module has no CLI. `criterion_gate`, `human_only`, `spec_stage`,
`markdown_section`, `observation_gate` and `wrap_gate` import it, so every gate
agrees on what a criterion is and on which lines of a spec body are structure.

One parser, `parse_criteria`, turns a spec body into its ordered list of
criterion identifiers: top-level `- ` bullets under a `## Acceptance
Criteria` heading, each prefixed `**ACn.**`. A `###` sub-heading groups
criteria without being one; a nested sub-bullet qualifies its parent rather
than forming its own criterion. The heading is anchored at line start (case
-insensitive — `## Acceptance criteria` satisfies it too), so an inline
mid-paragraph mention of `## Acceptance Criteria` does not satisfy it. The
parser is fence-aware: a fenced code block (``` or ~~~, with or without an
info string) is invisible to both the heading search and the criterion
scan, so a worked example anywhere in the spec body can neither forge a
heading anchor nor contribute a fabricated criterion. It is equally
comment-aware: a CommonMark HTML comment (`<!-- ... -->`) is invisible the
same way, to end of document if never closed — a comment renders as
nothing at all in every rendered view of the document, so structure hidden
inside one is structure a human reviewer never sees, and it must stay
invisible to the parser too. The heading search also rejects a second
unmasked occurrence of the heading it anchors on (`DuplicateHeadingError`):
a first-match-wins scan would silently anchor on whichever occurrence came
first.

Lines are split on the CommonMark line grammar only — `\r\n`, `\r`, `\n` —
never on Python's broader `str.splitlines()` set (U+2028, U+2029, NEL, `\v`,
`\f`, ...). None of those extra characters render as a line break to a human
or a CommonMark reader, so a heading or bullet hidden behind one inside an
ordinary prose paragraph is ordinary line content here too, not structure.
"""

from __future__ import annotations

import re

_AC_HEADING = "## Acceptance Criteria"
_AC_HEADING_RE = re.compile(r"^## Acceptance Criteria$", re.IGNORECASE)
_CRITERION_RE = re.compile(r"^-\s+\*\*(AC\d+)\.\*\*")
_FENCE_START_RE = re.compile(r"^(`{3,}|~{3,})")
_HTML_COMMENT_START_RE = re.compile(r"^<!--")
_DUPLICATE_AC_HEADING_REASON_CODE = "duplicate-acceptance-criteria-heading"

# CommonMark line endings only — \r\n, \r, \n — and nothing else. Python's
# str.splitlines() additionally breaks on \v, \f, \x1c-\x1e, NEL (\x85),
# U+2028 LINE SEPARATOR, and U+2029 PARAGRAPH SEPARATOR: none of those render
# as a line break in any CommonMark viewer, so a line split on the broader
# set can be tricked into anchoring a heading or bullet that is invisible to
# a human reader of the same spec body.
_COMMONMARK_LINE_RE = re.compile(r"\r\n|\r|\n")


def _mask_fenced_lines(lines: list[str]) -> list[bool]:
    """Return one boolean per line — True where the line is invisible to a
    human reader of the rendered document: a fence marker or a line inside a
    fenced code block (``` or ~~~, any info string), or an HTML comment
    marker or a line inside a CommonMark HTML comment (`<!-- ... -->`). Both
    gates that scan a spec body for structure share this one masker so they
    can never disagree about what counts as document structure.

    A fence closes only on a same-character marker at least as long as the
    one that opened it, per CommonMark. A comment closes on the first line
    containing `-->` at or after the line that opened it (same line included)
    — an unclosed comment masks every remaining line to end of document,
    exactly as a CommonMark renderer drops it. While inside either a fence or
    a comment, the other's start marker is not recognized — a fenced code
    block eats a literal `<!--` as ordinary code text, and an HTML comment
    eats a literal ``` as ordinary comment text, matching how a CommonMark
    reader parses each in isolation.
    """
    masked = [False] * len(lines)
    fence_char: str | None = None
    fence_len = 0
    in_comment = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if in_comment:
            masked[i] = True
            if "-->" in line:
                in_comment = False
            continue
        if fence_char is None:
            if _HTML_COMMENT_START_RE.match(stripped):
                masked[i] = True
                if "-->" not in stripped:
                    in_comment = True
                continue
            m = _FENCE_START_RE.match(stripped)
            if m:
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                masked[i] = True
            continue
        masked[i] = True
        m = _FENCE_START_RE.match(stripped)
        if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len:
            fence_char = None
    return masked


class DuplicateHeadingError(ValueError):
    """A second unmasked occurrence of a heading a gate anchors on was
    found — the section it names is not uniquely determined, so certifying
    against the first occurrence found would silently trust whichever one a
    first-match-wins scan happened to see first."""

    def __init__(self, heading: str, reason_code: str):
        self.reason_code = reason_code
        super().__init__(
            f"a second unmasked {heading!r} heading was found — the section "
            "it names is not uniquely determined"
        )


def _find_unique_heading(
    lines: list[str],
    masked: list[bool],
    heading_re: re.Pattern[str],
    heading: str,
    reason_code: str,
) -> int | None:
    """Return the index of the line following the sole unmasked occurrence
    of `heading_re`, or None if it does not occur at all. Raises
    DuplicateHeadingError if a second unmasked occurrence exists anywhere in
    the document, even one that comes after content already scanned under
    the first."""
    start: int | None = None
    for i, line in enumerate(lines):
        if masked[i]:
            continue
        if heading_re.match(line):
            if start is not None:
                raise DuplicateHeadingError(heading, reason_code)
            start = i + 1
    return start


def _iter_criterion_entries(spec_body: str):
    """Yield `(identifier_or_None, bullet_text)` for every top-level `- `
    bullet under the spec's `## Acceptance Criteria` heading. This is the one
    walk: `parse_criteria` and `parse_criteria_with_text` both call it rather
    than each re-deriving the walk from the masking primitives, so the two
    can never disagree about what a criterion is. Raises ValueError if the
    heading is not present at line start, or DuplicateHeadingError if a
    second unmasked occurrence exists.

    A `###` sub-heading is skipped as a grouping marker, and an indented
    sub-bullet is skipped as a criterion of its own — it qualifies its
    parent criterion instead, so it never yields its own identifier. The
    heading match is case-insensitive but still anchored at line start.
    Every fenced code block and every HTML comment is invisible to both the
    heading search and the bullet scan, so a worked example or a
    commented-out draft cannot forge a heading anchor or contribute a
    fabricated criterion.

    `bullet_text` joins the bullet's own line with every indented line that
    follows it — wrapped continuation prose, any nested `- ` sub-bullet (plus
    that sub-bullet's own wrapped continuation), and an indented continuation
    paragraph reached across one or more blank lines, since a sub-bullet
    qualifies its parent and its text belongs to the criterion it qualifies.
    A blank line does not by itself end the block: per CommonMark's loose-
    list rule, a list item continues across a blank line as long as an
    indented line eventually follows it. The block ends at the next unmasked
    top-level (unindented) `- ` bullet, a `##`/`###` heading, or a dedent to
    an unindented, non-blank line (including one preceded by one or more
    blank lines, which means the item's content is exhausted). A bullet with
    no `**ACn.**` prefix yields identifier `None` rather than being silently
    dropped — `parse_criteria` is the one that drops it; this walk does not.
    """
    lines = _COMMONMARK_LINE_RE.split(spec_body)
    masked = _mask_fenced_lines(lines)

    start = _find_unique_heading(
        lines, masked, _AC_HEADING_RE, _AC_HEADING, _DUPLICATE_AC_HEADING_REASON_CODE
    )
    if start is None:
        raise ValueError(f"spec body has no {_AC_HEADING!r} heading")

    n = len(lines)
    i = start
    while i < n:
        if masked[i]:
            i += 1
            continue
        line = lines[i]
        if line.startswith("## "):
            break
        if not line.startswith("- "):
            i += 1
            continue
        block = [line]
        j = i + 1
        while j < n:
            if masked[j]:
                j += 1
                continue
            nxt = lines[j]
            if nxt.startswith("## ") or nxt.startswith("### ") or nxt.startswith("- "):
                break
            stripped = nxt.strip()
            if stripped == "":
                # A blank line does not end a loose list item by itself —
                # look past it (and any further blank/masked lines) for the
                # next real line. If it is indented, the blank run is a
                # loose-list gap inside this same item and folds into the
                # block; otherwise the item's content ends here, before the
                # blank run, exactly as if the blank had not been peeked
                # past.
                k = j + 1
                while k < n and (masked[k] or lines[k].strip() == ""):
                    k += 1
                if k < n and lines[k][:1] in (" ", "\t"):
                    block.append(nxt)
                    j += 1
                    continue
                break
            if nxt[:1] in (" ", "\t"):
                # An indented line here is either a wrapped continuation of
                # the bullet's own prose or a nested sub-bullet (and that
                # sub-bullet's own wrapped continuation) — both qualify the
                # parent criterion rather than forming a criterion of their
                # own, so both fold into this block's text.
                block.append(nxt)
                j += 1
                continue
            break
        m = _CRITERION_RE.match(line)
        identifier = m.group(1) if m else None
        yield identifier, "\n".join(block)
        i = j


def parse_criteria(spec_body: str) -> list[str]:
    """Return the ordered criterion identifiers declared under the spec's
    top-level `## Acceptance Criteria` heading. Raises ValueError if that
    heading is not present at line start.

    This is the one parser: a `###` sub-heading is skipped as a grouping
    marker, and an indented sub-bullet is skipped as a qualifier of its
    parent criterion rather than a criterion of its own. The heading match
    is case-insensitive but still anchored at line start. Every fenced code
    block and every HTML comment is invisible to both the heading search
    and the criterion scan, so a worked example or a commented-out draft
    cannot forge a heading anchor or contribute a fabricated criterion. A
    second unmasked occurrence of the heading raises DuplicateHeadingError
    rather than silently anchoring on the first.
    """
    return [
        identifier
        for identifier, _text in _iter_criterion_entries(spec_body)
        if identifier is not None
    ]


def parse_criteria_with_text(spec_body: str) -> list[tuple[str | None, str]]:
    """Sibling accessor to `parse_criteria`, sharing its exact walk via
    `_iter_criterion_entries`. Returns every top-level bullet under the
    criteria heading as `(identifier_or_None, bullet_text)`, in document
    order — including an unprefixed bullet (`identifier` is `None`), which
    `parse_criteria` discards. `bullet_text` is the bullet's own line plus
    every indented line that follows it, including a nested sub-bullet's
    text — a sub-bullet qualifies its parent criterion, so its text belongs
    to the criterion it qualifies. Raises the same errors as `parse_criteria`.
    """
    return list(_iter_criterion_entries(spec_body))
