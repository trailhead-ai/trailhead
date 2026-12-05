"""The rules every docket runtime applies to an entry's note.

A note is trimmed of exactly the four characters in TRIM_CHARS (never Python's whole-whitespace strip), is
dropped when nothing is left, holds at most MAX_NOTE_CODE_POINTS code points (len() of the str, so an astral
character counts once) and holds no code point in REFUSED_RANGES. A text that is both too long and holds a
refused character is reported as too long.

A note is blank when every code point of the trimmed, non-empty text is in BLANK_RANGES: general category Zs,
U+2800, the Mongolian free variation selectors (U+180B-U+180D, U+180F) and the variation selectors
(U+FE00-U+FE0F, U+E0100-U+E01EF), all of which show as nothing. Setting a
blank note is refused ("note-blank"); a stored blank note is still read, kept, and can be replaced or cleared.

REFUSED_RANGES and BLANK_RANGES are inclusive (low, high) code-point ranges. REFUSED_RANGES is every code
point in the general categories Cc, Cf, Cs, Co, Zl and Zp, plus U+034F, U+115F, U+1160, U+3164 and U+FFA0.
Variation selectors stay allowed.
The tables are data, generated once by tests/fixtures/format/generate_note_rules.py from Unicode
15.0.0 (the unicodedata of the interpreter that ran it) and committed as literals; nothing is looked up at
runtime. tests/fixtures/format/note-rules.json carries the same constants and the verdict for each named
text, so every runtime that reads the list format can be held to one rule set.
"""
from __future__ import annotations

from bisect import bisect_right

TRIM_CHARS = " \t\n\r"
MAX_NOTE_CODE_POINTS = 200
REFUSED_RANGES: tuple[tuple[int, int], ...] = (
    (0x0000, 0x001F),
    (0x007F, 0x009F),
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x0600, 0x0605),
    (0x061C, 0x061C),
    (0x06DD, 0x06DD),
    (0x070F, 0x070F),
    (0x0890, 0x0891),
    (0x08E2, 0x08E2),
    (0x115F, 0x1160),
    (0x180E, 0x180E),
    (0x200B, 0x200F),
    (0x2028, 0x202E),
    (0x2060, 0x2064),
    (0x2066, 0x206F),
    (0x3164, 0x3164),
    (0xD800, 0xF8FF),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF9, 0xFFFB),
    (0x110BD, 0x110BD),
    (0x110CD, 0x110CD),
    (0x13430, 0x1343F),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0001, 0xE0001),
    (0xE0020, 0xE007F),
    (0xF0000, 0xFFFFD),
    (0x100000, 0x10FFFD),
)

BLANK_RANGES: tuple[tuple[int, int], ...] = (
    (0x0020, 0x0020),
    (0x00A0, 0x00A0),
    (0x1680, 0x1680),
    (0x180B, 0x180D),
    (0x180F, 0x180F),
    (0x2000, 0x200A),
    (0x202F, 0x202F),
    (0x205F, 0x205F),
    (0x2800, 0x2800),
    (0x3000, 0x3000),
    (0xFE00, 0xFE0F),
    (0xE0100, 0xE01EF),
)

NOTE_TOO_LONG = "note-too-long"
NOTE_REFUSED_CHARACTER = "note-refused-character"
NOTE_BLANK = "note-blank"

_LOWS = [lo for lo, _ in REFUSED_RANGES]
_BLANK_LOWS = [lo for lo, _ in BLANK_RANGES]


def _in_ranges(char: str, ranges: tuple[tuple[int, int], ...], lows: list[int]) -> bool:
    code = ord(char)
    i = bisect_right(lows, code) - 1
    return i >= 0 and code <= ranges[i][1]


def normalise(text: str) -> str | None:
    """The text trimmed of TRIM_CHARS; None when nothing is left."""
    return text.strip(TRIM_CHARS) or None


def problem(text: str) -> str | None:
    """Why an already-trimmed text cannot be a note: "note-too-long", "note-refused-character", or None."""
    if len(text) > MAX_NOTE_CODE_POINTS:
        return NOTE_TOO_LONG
    if any(_in_ranges(c, REFUSED_RANGES, _LOWS) for c in text):
        return NOTE_REFUSED_CHARACTER
    return None


def blank(text: str) -> bool:
    """True when an already-trimmed, non-empty text is made only of characters that show as nothing."""
    return bool(text) and all(_in_ranges(c, BLANK_RANGES, _BLANK_LOWS) for c in text)
