#!/usr/bin/env python3
"""Gauntlet answer: the check of what the answer reader read from the operator's words, and the store of settlements.

The answer reader (a worker) reads the design changes and the operator's words and writes `reading.json`:

    {"question": false, "readings": [{"change": 2, "settlement": "dispute", "reason": "<their words>"}, ...]}

`change` is a design change's number as the stop printed it (not its position in the list). `settlement` is one of
    recommend    follow the recommendation
    option       take an option (`option`: its 1-based position among the change's options)
    own-words    settle it in the operator's words (`decision`: the quoted wording the decisions list will hold)
    accept-risk  accept it as a risk (`reason`: a quote of why)
    dispute      push back (`reason`: a quote of why)
    leave        the operator said to leave it open (`reason`: an optional quote)
    none         the words do not answer it; the entry is ignored
`question: true` means the message asks something and settles nothing. Every `reason` and `decision` is a quote: a
non-blank substring of the operator's words, at most 1000 characters, or the whole reading is refused. A dispute or
an accepted risk that gives no reason is stored as `needs-reason` with no reason attached; the confirm stop asks for it.

    check_file(path, run_dir)    the file check of the reader's worker step: None, or (reason-code, reason), judged
                                 against the latest answer stored in the run directory's `answers` folder.
    settle(run_dir, folder, words)
                                 the settle step's work over the reading in `folder`: ("settled", {}) after storing the
                                 settlements it holds (those of design changes it names replace what was stored for
                                 them; the others are left as they were), ("question", {}) storing nothing, or
                                 ("refused", {reason-code, remedy}) storing nothing.

Settlements are kept in the run directory's `settlements.json` ({"settlements": {"<number>": {...}}}).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import gauntlet_render  # noqa: E402
import gauntlet_writeplan as gw  # noqa: E402
import run_dir as rd  # noqa: E402
import slice_steps  # noqa: E402
import spec_parts as sp  # noqa: E402

READING_FILE = "reading.json"
QUOTE_LIMIT = 1000
KEYS = {
    "recommend": (), "option": ("option",), "own-words": ("decision",), "accept-risk": ("reason",),
    "dispute": ("reason",), "leave": ("reason",), "none": (),
}
REMEDIES = {
    "bad-reading": "write reading.json as "
    '{"question": bool, "readings": [{"change": N, "settlement": KIND, ...}]}',
    "quote-not-in-words": "quote the operator's words exactly, copying them from the answer file, or leave the "
                          "reason out; never put words in their mouth",
    "unknown-change": "name a design change by the number the stop printed, one of those the answer is about",
    "repeated-change": "read each design change once, from every place the words mention it",
    "bad-settlement": "use one of: " + ", ".join(KEYS),
    "bad-option": "an option is its 1-based position among that design change's options",
    "no-decision": "settle in the operator's words by quoting them as `decision`",
    "bad-keys": "an entry holds only `change`, `settlement` and the one field its settlement takes",
    "no-answer": "the run holds no operator answer to read",
}


class _Bad(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _said(text: str, words: str) -> bool:
    """Whether `text` is in `words` and starts and ends on a word boundary there, so a fragment of a longer word
    (`agree` out of `disagree`) is not a quote."""
    head = r"(?<!\w)" if re.match(r"\w", text) else ""
    tail = r"(?!\w)" if re.search(r"\w\Z", text) else ""
    return re.search(head + re.escape(text) + tail, words) is not None


def _quote(entry: dict, key: str, words: str, number) -> str | None:
    text = entry.get(key)
    if text is None:
        return None
    if not isinstance(text, str) or not text.strip() or len(text) > QUOTE_LIMIT or not _said(text, words):
        raise _Bad("quote-not-in-words", f"the {key} given for design change {number} is not words the operator "
                                         f"said, exactly")
    return text


def _entry(entry, changes: dict[int, dict], words: str) -> tuple[int, dict] | None:
    if not isinstance(entry, dict) or not isinstance(entry.get("change"), int) or isinstance(entry["change"], bool):
        raise _Bad("bad-reading", "a reading names no design change number")
    number, kind = entry["change"], entry.get("settlement")
    if number not in changes:
        raise _Bad("unknown-change", f"there is no design change {number}")
    if kind not in KEYS:
        raise _Bad("bad-settlement", f"design change {number}: {kind!r} is not a settlement")
    if set(entry) - {"change", "settlement", *KEYS[kind]}:
        raise _Bad("bad-keys", f"design change {number}: a {kind} entry holds {', '.join(KEYS[kind]) or 'nothing'} "
                               f"besides its number and settlement")
    if kind == "none":
        return None
    if kind == "option":
        option = entry.get("option")
        count = len(changes[number].get("options") or [])
        if not isinstance(option, int) or isinstance(option, bool) or not 1 <= option <= count:
            raise _Bad("bad-option", f"design change {number} has {count} options; {option!r} is not one of them")
        return number, {"settlement": "option", "option": option}
    if kind == "own-words":
        decision = _quote(entry, "decision", words, number)
        if decision is None:
            raise _Bad("no-decision", f"design change {number} is settled in the operator's words but quotes none")
        return number, {"settlement": "own-words", "decision": decision}
    if kind in ("accept-risk", "dispute"):
        reason = _quote(entry, "reason", words, number)
        return number, ({"settlement": kind, "reason": reason} if reason is not None
                        else {"settlement": gw.NEEDS_REASON})
    if kind == "leave":
        reason = _quote(entry, "reason", words, number)
        return number, {"settlement": "leave", **({"reason": reason} if reason is not None else {})}
    return number, {"settlement": "recommend"}


def _read(folder: Path, changes: list[dict], words: str) -> tuple[bool, dict[int, dict]]:
    path = Path(folder) / READING_FILE
    try:
        doc = slice_steps.read_json(path, "bad-reading")
    except slice_steps.StepFailed:
        raise _Bad("bad-reading", f"{READING_FILE} is missing or is not JSON") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("question"), bool) or \
            not isinstance(doc.get("readings"), list):
        raise _Bad("bad-reading", f"{READING_FILE} holds no question flag and readings list")
    if doc["question"]:
        return True, {}
    by_number = {c["number"]: c for c in changes}
    found: dict[int, dict] = {}
    for entry in doc["readings"]:
        got = _entry(entry, by_number, words)
        number = entry["change"]
        if number in found or (got is None and any(e.get("change") == number for e in doc["readings"]
                                                     if e is not entry)):
            raise _Bad("repeated-change", f"design change {number} is read more than once")
        if got is not None:
            found[got[0]] = got[1]
    return False, found


def _latest_answer(run_root: Path) -> str:
    named = []
    for path in (Path(run_root) / "answers").glob("*.txt"):
        m = re.fullmatch(r"(\d+)-[a-z-]+-(\d+)\.txt", path.name)
        if m:
            named.append(((int(m[1]), int(m[2])), path))
    if not named:
        raise _Bad("no-answer", "the run holds no operator answer")
    return rd.read_regular_text(max(named)[1])


def check_file(path, run_dir=None):
    """None when the reading at `path` holds against the run's latest answer, or (reason-code, reason)."""
    try:
        _read(Path(path).parent, gauntlet_render.current_changes(run_dir), _latest_answer(run_dir))
    except _Bad as bad:
        return bad.code, str(bad)
    except slice_steps.StepFailed as failed:
        return failed.code, str(failed)
    return None


def settle(run_root, folder, words: str):
    run_root = Path(run_root)
    try:
        question, found = _read(Path(folder), gauntlet_render.current_changes(run_root), words)
    except _Bad as bad:
        return "refused", {"reason-code": [bad.code], "remedy": [REMEDIES[bad.code]]}
    if question:
        return "question", {}
    kept = {str(n): s for n, s in gw.read_settlements(run_root).items()}
    kept.update({str(n): s for n, s in found.items()})
    sp.write_json_atomically(str(run_root / gw.SETTLEMENTS_FILE),
                             {"settlements": {k: kept[k] for k in sorted(kept, key=int)}})
    return "settled", {}
