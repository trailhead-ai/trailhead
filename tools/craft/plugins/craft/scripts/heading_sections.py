#!/usr/bin/env python3
"""Read the sections of an agent-instruction file that a single-section declaration lives under.

    extract_sections(text, heading_re) -> list[str]

Returns the body of every unfenced heading `heading_re` matches, in order, so a caller can treat a repeated
heading as ambiguous rather than letting the first win. Lines inside a fenced code block (``` or ~~~) are never
read as headings. A body runs to the next unfenced `#`/`##` heading, setext H1/H2 heading, or the end of the
document.
"""

from __future__ import annotations

import re

_TERMINATOR_HEADING_RE = re.compile(r"^#{1,2}\s")
_SETEXT_H1_UNDERLINE_RE = re.compile(r"^=+\s*$")
_SETEXT_H2_UNDERLINE_RE = re.compile(r"^-+\s*$")
_FENCE_START_RE = re.compile(r"^(`{3,}|~{3,})")


def _fence_mask(lines: list[str]) -> list[bool]:
    """Return one boolean per line — True where the line is a fence marker
    or a line inside a fenced code block (``` or ~~~, any info string). A
    fence closes only on a same-character marker at least as long as the one
    that opened it, per CommonMark. Heading detection skips masked lines, so
    a heading-looking line inside someone's fenced example is never mistaken
    for real document structure."""
    masked = [False] * len(lines)
    fence_char: str | None = None
    fence_len = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if fence_char is None:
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


def _is_terminator_start(lines: list[str], fenced: list[bool], i: int) -> bool:
    """True when line `i` (already known unfenced) begins a heading that
    terminates a section: an ATX `#`/`##` heading on that line itself, or a
    setext heading — a non-blank title line immediately followed (no blank
    line between) by an unfenced line of only `=` (setext H1) or only `-`
    (setext H2).

    Setext H2 is included deliberately: a `---`/`===` underline immediately
    below prose is, per CommonMark, indistinguishable from a real heading
    boundary, and the ATX terminator already treats `##` the same as `#`.
    Requiring the title line to be non-blank is what keeps an ordinary
    thematic break (a bare `---` preceded by a blank line, a common plain
    divider) from being mistaken for a setext H2 — CommonMark applies the
    same disambiguation."""
    if _TERMINATOR_HEADING_RE.match(lines[i]):
        return True
    if lines[i].strip() == "":
        return False
    if i + 1 >= len(lines) or fenced[i + 1]:
        return False
    nxt = lines[i + 1]
    return bool(_SETEXT_H1_UNDERLINE_RE.match(nxt) or _SETEXT_H2_UNDERLINE_RE.match(nxt))


def extract_sections(text: str, heading_re: re.Pattern[str]) -> list[str]:
    """Return the body of every unfenced heading `heading_re` matches in
    the document, in order — not just the first. A document with more than
    one such heading is caught by the caller as ambiguous rather than
    letting the first heading win silently. Each body spans every line
    after its heading line up to (but not including) the next unfenced
    terminator heading (ATX `##`/`#`, or setext H1/H2), or the end of the
    document."""
    lines = re.split(r"\r\n|\r|\n", text)
    fenced = _fence_mask(lines)

    sections: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        if not fenced[i] and heading_re.match(lines[i]):
            j = i + 1
            body_lines: list[str] = []
            while j < n:
                if not fenced[j] and _is_terminator_start(lines, fenced, j):
                    break
                body_lines.append(lines[j])
                j += 1
            sections.append("\n".join(body_lines))
            i = j
        else:
            i += 1
    return sections
