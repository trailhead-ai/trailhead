"""Regenerates the note-rule fixtures by hand; never run at test time or at runtime.

    python generate_note_rules.py --ranges   print the REFUSED_RANGES literal for docket/note_rules.py
    python generate_note_rules.py --blank-ranges   print the BLANK_RANGES literal for docket/note_rules.py
    python generate_note_rules.py            write note-rules.json and the valid/list-note*.json fixtures

The refused ranges are every code point in general categories Cc, Cf, Cs, Co, Zl and Zp, plus U+034F,
U+115F, U+1160, U+3164 and U+FFA0, as the interpreter's unicodedata knows them. The Unicode version is
printed by --ranges and stored in note-rules.json as "unicode_version". The valid list fixtures are
written by the docket store itself, so they hold the exact bytes the Python writer produces.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parents[2] / "plugins" / "docket"

CATEGORIES = {"Cc", "Cf", "Cs", "Co", "Zl", "Zp"}
BLANK_CATEGORIES = {"Zs"}
BLANK_EXTRAS = ((0x2800, 0x2800), (0xFE00, 0xFE0F), (0xE0100, 0xE01EF))
EXTRAS = (0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0)
TRIM = [" ", "\t", "\n", "\r"]
MAX_CODE_POINTS = 200
EMOJI = chr(0x1F600)


def refused_ranges() -> list[list[int]]:
    points = [cp for cp in range(0x110000) if unicodedata.category(chr(cp)) in CATEGORIES]
    points = sorted(set(points) | set(EXTRAS))
    ranges: list[list[int]] = []
    for cp in points:
        if ranges and ranges[-1][1] == cp - 1:
            ranges[-1][1] = cp
        else:
            ranges.append([cp, cp])
    return ranges


def blank_ranges() -> list[list[int]]:
    points = {cp for cp in range(0x110000) if unicodedata.category(chr(cp)) in BLANK_CATEGORIES}
    for lo, hi in BLANK_EXTRAS:
        points |= set(range(lo, hi + 1))
    ranges: list[list[int]] = []
    for cp in sorted(points):
        if ranges and ranges[-1][1] == cp - 1:
            ranges[-1][1] = cp
        else:
            ranges.append([cp, cp])
    return ranges


def text_cases(ranges: list[list[int]], blanks: list[list[int]]) -> list[dict]:
    cases: list[tuple[str, str]] = [
        ("plain", "Call the vendor on Monday"),
        ("non-ascii", "caf" + chr(0xE9) + " " + chr(0x2713)),
        ("astral-200", EMOJI * 200),
        ("astral-201", EMOJI * 201),
        ("empty", ""),
        ("only-trim-characters", "".join(TRIM) + " "),
        ("inner-space", "a b"),
        ("inner-tab", "a\tb"),
        ("inner-line-feed", "a\nb"),
        ("no-break-space-is-not-trimmed", chr(0xA0) + "x"),
        ("variation-selector", "a" + chr(0xFE0F)),
        ("variation-selector-supplement", "a" + chr(0xE0100)),
        ("lone-high-surrogate", "a" + chr(0xD800) + "b"),
        ("lone-low-surrogate", chr(0xDC00)),
        ("too-long-and-refused-is-too-long", EMOJI * 201 + chr(0)),
        ("only-no-break-spaces", chr(0xA0) * 3),
        ("only-ideographic-spaces", chr(0x3000) * 2),
        ("only-braille-blank", chr(0x2800)),
        ("only-variation-selector", chr(0xFE0F)),
        ("only-variation-selector-supplement", chr(0xE0100)),
        ("mixed-blanks", chr(0xA0) + chr(0x3000) + chr(0x2800) + chr(0xFE0F)),
        ("visible-character-among-blanks", chr(0xA0) + chr(0x3000) + "x" + chr(0x2800)),
        ("200-after-trim", " " + EMOJI * 200 + "\n"),
    ]
    for ch, name in zip(TRIM, ["space", "tab", "line-feed", "carriage-return"]):
        cases.append(("leading-" + name, ch + "x"))
        cases.append(("trailing-" + name, "x" + ch))
    for lo, hi in ranges:
        cases.append(("first-of-%04X-%04X" % (lo, hi), "a" + chr(lo) + "b"))
        cases.append(("last-of-%04X-%04X" % (lo, hi), "a" + chr(hi) + "b"))
        if lo > 0:
            cases.append(("below-%04X-%04X" % (lo, hi), "a" + chr(lo - 1) + "b"))
        if hi < 0x10FFFF:
            cases.append(("above-%04X-%04X" % (lo, hi), "a" + chr(hi + 1) + "b"))

    def refused(text: str) -> bool:
        return any(lo <= ord(c) <= hi for c in text for lo, hi in ranges)

    def blank(text: str) -> bool:
        return all(any(lo <= ord(c) <= hi for lo, hi in blanks) for c in text)

    out = []
    for name, text in cases:
        trimmed = text.strip("".join(TRIM)) or None
        problem = None
        if trimmed is not None:
            if len(trimmed) > MAX_CODE_POINTS:
                problem = "note-too-long"
            elif refused(trimmed):
                problem = "note-refused-character"
        is_blank = problem is None and trimmed is not None and blank(trimmed)
        out.append({"name": name, "text": text, "normalised": trimmed, "problem": problem, "blank": is_blank})
    return out


def write_rules_fixture() -> None:
    ranges = refused_ranges()
    blanks = blank_ranges()
    doc = {
        "unicode_version": unicodedata.unidata_version,
        "trim": TRIM,
        "max_code_points": MAX_CODE_POINTS,
        "refused_ranges": ranges,
        "blank_ranges": blanks,
        "cases": text_cases(ranges, blanks),
    }
    (HERE / "note-rules.json").write_text(json.dumps(doc, indent=1) + "\n")


def write_valid_fixtures() -> None:
    sys.path.insert(0, str(PLUGIN_ROOT))
    from docket.store import DocketList, Entry, Store

    note = "caf" + chr(0xE9) + " " + chr(0x2713) + " " + EMOJI + " " + chr(0x1D11E)
    lists = {
        "list-note.json": (Entry("task", "alpha", None, (), note), Entry("task", "beta")),
        "list-note-dependency.json": (
            Entry("task", "alpha", None, (("task", "beta"),), "Wait for the quote"),
            Entry("task", "beta"),
        ),
        "list-note-blob.json": (Entry("blob", "a-note", None, (), "Pinned for later"),),
    }
    for name, entries in lists.items():
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            Store(Path(tmp)).write_list("proj", DocketList(entries))
            written = (Path(tmp) / "sites" / "docket" / "lists" / "proj.json").read_bytes()
        (HERE / "valid" / name).write_bytes(written)


def main(argv: list[str]) -> None:
    if argv == ["--ranges"]:
        print("# Unicode", unicodedata.unidata_version)
        print("REFUSED_RANGES = (")
        for lo, hi in refused_ranges():
            print("    (0x%04X, 0x%04X)," % (lo, hi))
        print(")")
        return
    if argv == ["--blank-ranges"]:
        print("# Unicode", unicodedata.unidata_version)
        print("BLANK_RANGES = (")
        for lo, hi in blank_ranges():
            print("    (0x%04X, 0x%04X)," % (lo, hi))
        print(")")
        return
    write_rules_fixture()
    write_valid_fixtures()


if __name__ == "__main__":
    main(sys.argv[1:])
