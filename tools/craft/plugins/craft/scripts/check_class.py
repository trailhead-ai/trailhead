#!/usr/bin/env python3
"""The class a waiting check resolves to. This module has no CLI and does no I/O.

`class_of(entry, criterion_text)` returns a `CheckClass(kind, detail)`:

    ("stopgap", "<vault>/task/<name>")    a machine could check it once the gap task builds the means
    ("human-only", "<sense or act>")      it needs a person's body or senses, named
    ("unclassified", "")                  it states neither

The first source that answers decides: the entry's own `class` field; else the
criterion's `*Stopgap: ...*` or `*Human-only: ...*` qualifier, read with
criterion_gate's patterns; else unclassified. A criterion carrying both
qualifiers (or one twice), a malformed qualifier, or a trailer naming an
automated method is unclassified: the list cannot tell what would check it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import NamedTuple

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import criterion_gate  # noqa: E402
import waiting  # noqa: E402

STOPGAP = waiting.CLASS_STOPGAP
HUMAN_ONLY = waiting.CLASS_HUMAN_ONLY
UNCLASSIFIED = "unclassified"


class CheckClass(NamedTuple):
    kind: str
    detail: str = ""


def class_of(entry: waiting.WaitingEntry, criterion_text: str) -> CheckClass:
    if entry.class_word is not None:
        return CheckClass(entry.class_word, entry.class_detail or "")
    return _from_criterion(criterion_text)


def _from_criterion(text: str) -> CheckClass:
    _problem, method = criterion_gate._check_trailer(text)
    if method != "manual-check":
        return CheckClass(UNCLASSIFIED)
    flat = criterion_gate._flat(text)
    stopgaps = criterion_gate._STOPGAP_RE.findall(flat)
    humans = criterion_gate._HUMAN_ONLY_RE.findall(flat)
    if len(stopgaps) + len(humans) != 1:
        return CheckClass(UNCLASSIFIED)
    if stopgaps:
        link = stopgaps[0].strip().removesuffix(".").strip()
        if criterion_gate._LINK_RE.fullmatch(link):
            return CheckClass(STOPGAP, link)
        return CheckClass(UNCLASSIFIED)
    sense = humans[0].partition(criterion_gate._SENSE_SEPARATOR)[0].strip().rstrip(".").strip()
    if criterion_gate._is_meaningfully_nonempty(sense):
        return CheckClass(HUMAN_ONLY, sense)
    return CheckClass(UNCLASSIFIED)
