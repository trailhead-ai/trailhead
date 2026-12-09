#!/usr/bin/env python3
"""Plan reply: the one grammar of the operator's reply at the plan stop. It reads text and touches nothing else.

The stop takes the operator's whole message as one answer of kind `reply`. `parse(text)` reads it line by line; blank
lines are ignored and every other line is exactly one of:

    C<n> [:] accept|dispute|fix [:|-|—] [words]   a Critical. The verb is case-insensitive and so is the `C`. `accept`
                          records `accepted-as-risk: <words>` (`accepted` when there are none), `dispute` records
                          `disputed: <words>` and `fix` records `fix requested: <words>`; `dispute` and `fix` need
                          words.
                          A `fix` line is also a change the reviser must make.
    Q<n>: <words>         the operator's answer to parked question Q<n>.
    D<n>: <words>         the operator's override of the call D<n> the worker made alone.
    anything else         a change to the plan, in the operator's words (a leading `change:` is dropped).

`Reply` holds what the lines say: `criticals` (`CriticalLine`, in reply order), `answers` and `overrides` ({id: words})
and `changes` (the change texts, `fix` words not included: the reviser reads the stored reply itself). `problems` is
every `(line number, what is wrong)` the text alone shows, all of them, never only the first: an empty reply, a
Critical line with an unknown or missing verb, a line missing the words it needs, an id given twice. Whether the
records hold an id, the stop showed a Critical or a Critical is already settled is for the caller, which holds the
records: plan_dispose.py checks them and writes; plan_mark.py and plan_apply.py read the same reply for its answers and
overrides, and never look at the Critical lines again (they were settled before the revision began).

`FORM` is the grammar as one sentence for a refusal; `CRITICAL_FORM` is the Critical line alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CRITICAL_FORM = "C<n> accept|dispute|fix: <your words>"
FORM = f"one line each: {CRITICAL_FORM}, Q<n>: <your words>, D<n>: <your words>, or any other line as a change"
VERBS = ("accept", "dispute", "fix")
_CRITICAL = re.compile(r"(C[1-9][0-9]*)\b[ \t]*:?[ \t]*(.*)", re.IGNORECASE)
_VERB = re.compile(r"([A-Za-z]+)\b[ \t]*(?:[:\-—–][ \t]*)?(.*)")
_ANSWER = re.compile(r"(Q[1-9][0-9]*)[ \t]*:[ \t]*(.*)", re.IGNORECASE)
_OVERRIDE = re.compile(r"(D[1-9][0-9]*)[ \t]*:[ \t]*(.*)", re.IGNORECASE)
_CHANGE = re.compile(r"change[ \t]*:[ \t]*(.*)", re.IGNORECASE)
_NEEDS = {"dispute": "needs your reason", "fix": "needs the change you want"}


@dataclass(frozen=True)
class CriticalLine:
    line: int
    id: str
    verb: str
    words: str


@dataclass
class Reply:
    criticals: list[CriticalLine] = field(default_factory=list)
    answers: dict[str, str] = field(default_factory=dict)
    overrides: dict[str, str] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)
    problems: list[tuple[int, str]] = field(default_factory=list)
    lines: dict[str, int] = field(default_factory=dict)

    @property
    def asks_for_revision(self) -> bool:
        """True when the reply holds anything the reviser acts on: an answer, an override, a change or a fix."""
        return bool(self.answers or self.overrides or self.changes or any(c.verb == "fix" for c in self.criticals))


def parse(text: str) -> Reply:
    reply = Reply()
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line:
            _read_line(reply, number, line)
    if not reply.lines and not reply.changes and not reply.problems:
        reply.problems.append((1, "the reply is empty"))
    reply.problems.sort()
    return reply


def _once(reply: Reply, number: int, ident: str) -> bool:
    if ident in reply.lines:
        reply.problems.append((number, f"{ident} is given twice (first on line {reply.lines[ident]})"))
        return False
    reply.lines[ident] = number
    return True


def _read_line(reply: Reply, number: int, line: str) -> None:
    found = _CRITICAL.fullmatch(line)
    if found:
        _critical(reply, number, found.group(1).upper(), found.group(2).strip())
        return
    for pattern, store in ((_ANSWER, reply.answers), (_OVERRIDE, reply.overrides)):
        found = pattern.fullmatch(line)
        if found:
            ident, words = found.group(1).upper(), found.group(2).strip()
            if not words:
                reply.problems.append((number, f"{ident} has no words"))
            elif _once(reply, number, ident):
                store[ident] = words
            return
    found = _CHANGE.fullmatch(line)
    if found:
        line = found.group(1).strip()
        if not line:
            reply.problems.append((number, "change: has no words"))
            return
    reply.changes.append(line)


def _critical(reply: Reply, number: int, ident: str, rest: str) -> None:
    found = _VERB.fullmatch(rest)
    if found is None:
        reply.problems.append((number, f"{ident} has no verb (use accept, dispute or fix)"))
        return
    verb, words = found.group(1).lower(), found.group(2).strip()
    if verb not in VERBS:
        reply.problems.append((number, f"{ident} has the unknown verb '{found.group(1)[:20]}' "
                                       f"(use accept, dispute or fix)"))
    elif verb in _NEEDS and not words:
        reply.problems.append((number, f"{ident} {verb} {_NEEDS[verb]}"))
    elif _once(reply, number, ident):
        reply.criticals.append(CriticalLine(number, ident, verb, words))
