#!/usr/bin/env python3
"""Reads the operator's reply to a check-run prompt. No CLI, no I/O.

`read_batch_reply(reply, question_ids)` reads the reply to one batch of checks, given the batch's question ids in
batch order. A reply that starts with `{` is the engine's choice-form answers ({question_id: {choice, words}});
anything else is text mode, one line per check: its number in the batch (from 1), the answer word, then the note.
It returns `Answered` (one `Answer` per check, in batch order), `Stopped`, `Undo` (only when `allow_undo` is set),
or `Refused` (a reason and what to do
to ask again; the whole reply is refused, nothing is read from it). A refusal names the line number or the
question, never the operator's text. A check number is plain ASCII digits, at most `MAX_NUMBER_DIGITS` of them.

An answer word is the whole first word of the reply or line: passed, failed, close or skip. A reply is a stop
only when its whole trimmed text is `stop`; in choice form, any question with no choice whose words, trimmed,
are exactly `stop` stops the whole prompt. The word stop inside a note is a note.
With `allow_undo` set, undo reads the same way: a reply whose whole trimmed text is `undo`, or in choice form any
question with no choice whose words, trimmed, are exactly `undo`, is an `Undo`, which carries no answers and saves
nothing; stop wins over undo. Without `allow_undo` an undo reply is refused as any other unreadable reply.

`needing_description(answers)` gives the numbers of the failed answers with no note: one follow-up asks for them.
`read_followup_reply(reply, numbers)` reads that follow-up: one line per check, its number then its description.
It returns `Described` (descriptions by number, and the numbers left blank, which stay unsaved), `Stopped` or
`Refused`.
"""

from __future__ import annotations

import json
from typing import NamedTuple

ANSWER_WORDS = ("passed", "failed", "close", "skip")
STOP = "stop"
UNDO = "undo"
TEXT_SHAPE = "answer with one line per check: its number, then passed, failed, close or skip, then your note"
FORM_SHAPE = "answer each question with a choice, or type passed, failed, close or skip first, then your note"
MAX_NUMBER_DIGITS = 4
FOLLOWUP_SHAPE = "write one line per check: its number, then what failed; leave one blank to skip it"


class Answer(NamedTuple):
    kind: str
    note: str


class Answered(NamedTuple):
    answers: tuple


class Stopped(NamedTuple):
    pass


class Undo(NamedTuple):
    pass


class Refused(NamedTuple):
    reason: str
    ask_again: str


class Described(NamedTuple):
    descriptions: dict
    unsaved: tuple


def _is_stop(text: str) -> bool:
    return text.strip().lower() == STOP


def _is_undo(text: str) -> bool:
    return text.strip().lower() == UNDO


def _split_first_word(text: str) -> tuple[str, str]:
    parts = text.strip().split(None, 1)
    if not parts:
        return "", ""
    return parts[0], parts[1].strip() if len(parts) > 1 else ""


def _typed(text: str) -> Answer | None:
    word, note = _split_first_word(text)
    if word.lower() in ANSWER_WORDS:
        return Answer(word.lower(), note)
    return None


def _read_form(reply: str, ids, allow_undo: bool) -> Answered | Stopped | Undo | Refused:
    try:
        data = json.loads(reply)
    except (ValueError, RecursionError):
        return Refused("the reply is not a JSON object of answers", FORM_SHAPE)
    if not isinstance(data, dict):
        return Refused("the reply is not a JSON object of answers", FORM_SHAPE)
    entries = []
    for qid in ids:
        entry = data.get(qid)
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("words", ""), str)
            or not (entry.get("choice") is None or isinstance(entry["choice"], str))
        ):
            return Refused(f"the answer to question {qid} is not a choice and words", FORM_SHAPE)
        entries.append((qid, entry.get("choice"), entry.get("words", "")))
    if any(choice is None and _is_stop(words) for _, choice, words in entries):
        return Stopped()
    if allow_undo and any(choice is None and _is_undo(words) for _, choice, words in entries):
        return Undo()
    answers = []
    for number, (qid, choice, words) in enumerate(entries, 1):
        if choice is not None:
            if choice.strip().lower() not in ANSWER_WORDS:
                return Refused(f"check {number}: the choice is not passed, failed, close or skip", FORM_SHAPE)
            answers.append(Answer(choice.strip().lower(), words.strip()))
            continue
        typed = _typed(words)
        if typed is None:
            return Refused(f"check {number}: the reply does not start with passed, failed, close or skip", FORM_SHAPE)
        answers.append(typed)
    return Answered(tuple(answers))


def _numbered_lines(reply: str, numbers, shape: str):
    """Yields (number, rest) per non-blank line, or a Refused for a line that does not start with a listed number."""
    lines = []
    seen = set()
    for line_number, line in enumerate(reply.splitlines(), 1):
        if not line.strip():
            continue
        head, rest = _split_first_word(line)
        if not (head.isascii() and head.isdigit() and len(head) <= MAX_NUMBER_DIGITS) or int(head) not in numbers:
            return Refused(f"line {line_number} does not start with the number of a check asked", shape)
        if int(head) in seen:
            return Refused(f"check {int(head)} is answered more than once", shape)
        seen.add(int(head))
        lines.append((int(head), rest))
    return lines


def read_batch_reply(reply: str, question_ids, allow_undo: bool = False) -> Answered | Stopped | Undo | Refused:
    ids = list(question_ids)
    if _is_stop(reply):
        return Stopped()
    if allow_undo and _is_undo(reply):
        return Undo()
    if reply.lstrip().startswith("{"):
        return _read_form(reply, ids, allow_undo)
    lines = _numbered_lines(reply, set(range(1, len(ids) + 1)), TEXT_SHAPE)
    if isinstance(lines, Refused):
        return lines
    by_number = {}
    for number, rest in lines:
        answer = _typed(rest)
        if answer is None:
            return Refused(f"check {number}: the line does not give passed, failed, close or skip", TEXT_SHAPE)
        by_number[number] = answer
    missing = [n for n in range(1, len(ids) + 1) if n not in by_number]
    if missing:
        return Refused(f"no answer for check {', '.join(map(str, missing))}", TEXT_SHAPE)
    return Answered(tuple(by_number[n] for n in range(1, len(ids) + 1)))


def needing_description(answers) -> tuple:
    return tuple(n for n, a in enumerate(answers, 1) if a.kind == "failed" and not a.note.strip())


def read_followup_reply(reply: str, numbers) -> Described | Stopped | Refused:
    asked = tuple(numbers)
    if _is_stop(reply):
        return Stopped()
    lines = _numbered_lines(reply, set(asked), FOLLOWUP_SHAPE)
    if isinstance(lines, Refused):
        return lines
    described = {n: rest for n, rest in lines if rest}
    return Described(described, tuple(n for n in asked if n not in described))
