#!/usr/bin/env python3
"""The file check of the stop advisor's three files, run by run_dir.py when the advisor's report names its outcome.

The run engine starts the stop advisor on the `advisor` branch of an ask step that declares one (run_engine.py) and
writes `advisor-inputs.json` into the step folder before each attempt: the stop's answer kinds (never `stop`) and the
mode, `decide` (the advisor answers the stop itself or escalates) or `translate` (it turns the operator's words into
the stop's answer). The advisor's report outcome names one file, each one JSON object with exactly these keys:

    decided    answer.json      {"kind", "text", "calls"}: an answer kind the stop takes, the exact words the stop is
                                answered with (empty for a kind that takes none), and the calls it made.
    escalated  escalation.json  {"proposal", "reasons", "alternatives", "needs", "why_not_self", "reply_mode",
                                "records", "unsure", "findings", "calls"}: what the advisor would do, shown to the
                                operator as "I think we should <proposal>, because:" and its reasons. Each reason is
                                {"claim", "rests_on"}: a short claim and the record (kind/name) or stated constraint it
                                rests on, one to five of them. Each alternative is {"option", "cost"}, one or more.
                                `needs` is `judgment` (a call only the operator can make), `context` (a fact it
                                cannot reach) or `unknowable` (a question nobody can answer yet); `reply_mode` is
                                `one-reply` or `sidebar`; `records` lists the records its search found (may be
                                empty). `findings` (may be empty) lists the review findings the advisor settled, each
                                {"finding", "did", "why"} with `did` one of `fixed`, `accepted` or `dropped`. An
                                escalation is written in either mode: a challenged reason can lead to a new proposal.
    followup   followup.json    {"explanation", "question"}: translate mode only. A plain question when the words do
                                not settle the answer, or, when the operator asked why about a reason, the reason and
                                the record behind it opened up (`explanation`, may be empty) and the question again.

Either file may also carry `tier`: {"tier", "reason"}, a tier of tier.py's `TIERS` and why the change needs it,
when the advisor sees a risk the change's paths cannot show (a send to real users from an ordinary file). The engine
raises the run's tier to it (tier.py only ever raises); a tier that is not one of them, or a missing reason, fails
the attempt (`tier-shape`).

A call is {"call", "rested_on", "odds", "cost", "decided"}: what was decided, what it rested on, the stated odds of
being right (a number from 0 to 1), the cost of being wrong (`time-only`, `costly-testable` or `costly-untestable`)
and whether the advisor took it (true) or left it to the operator (false). The rule the advisor works by is checked
here, not only asked of it: a `costly-untestable` call is never taken (`untestable-call-decided`), a decided answer
leaves no call open (`decided-with-open-call`), an escalation leaves at least one open (`escalates-nothing`), and
the advisor never ends the run (`advisor-stops-run`). The stated odds are recorded for calibration and decide nothing.

`check_file(path, run_dir)` returns None when the file holds, else (reason-code, reason).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import tier as tiers

INPUTS_FILE = "advisor-inputs.json"
ANSWER_FILE = "answer.json"
ESCALATION_FILE = "escalation.json"
FOLLOWUP_FILE = "followup.json"
COSTS = ("time-only", "costly-testable", "costly-untestable")
UNTESTABLE = "costly-untestable"
NEEDS = ("judgment", "context", "unknowable")
REPLY_MODES = ("one-reply", "sidebar")
CALL_KEYS = {"call", "rested_on", "odds", "cost", "decided"}
ESCALATION_KEYS = {
    "proposal", "reasons", "alternatives", "needs", "why_not_self", "reply_mode", "records", "unsure", "findings",
    "calls",
}
DISPOSITIONS = ("fixed", "accepted", "dropped")
REASONS_MAX = 5
TEXT_MAX = 65536
QUESTION_MAX = 600

REMEDIES = {
    "advisor-stops-run": "never answer stop: escalate instead when the run should end",
    "answer-kind-not-taken": "answer with one of the kinds advisor-inputs.json lists",
    "untestable-call-decided": "a call whose cost is costly-untestable is escalated (decided false), never taken",
    "decided-with-open-call": "a decided answer takes every call; escalate when one is left to the operator",
    "escalates-nothing": "an escalation leaves at least one call to the operator (decided false)",
    "reason-shape": "give one to five reasons, each a claim and the record or stated constraint it rests_on",
    "followup-without-words": "ask a follow-up only about the operator's words; otherwise answer or escalate",
    "advisor-file-shape": "write the file with exactly the keys and types the procedure gives",
    "call-shape": "give each call exactly call, rested_on, odds (0 to 1), cost and decided",
    "tier-shape": "give tier as {\"tier\": one of trivial normal sensitive, \"reason\": why}, or leave it out",
}


class _Bad(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


def _text(value, what: str, *, empty_ok: bool = False, limit: int = TEXT_MAX) -> str:
    if not isinstance(value, str) or (not empty_ok and not value.strip()) or len(value) > limit:
        raise _Bad("advisor-file-shape", f"{what} must be a {'' if empty_ok else 'non-empty '}text")
    return value


def _calls(value) -> list[dict]:
    if not isinstance(value, list):
        raise _Bad("call-shape", "calls must be a list")
    for call in value:
        if not isinstance(call, dict) or set(call) != CALL_KEYS:
            raise _Bad("call-shape", f"a call must have exactly the keys {' '.join(sorted(CALL_KEYS))}")
        for key in ("call", "rested_on"):
            if not isinstance(call[key], str) or not call[key].strip() or len(call[key]) > QUESTION_MAX:
                raise _Bad("call-shape", f"a call's {key} must be a non-empty text")
        odds = call["odds"]
        if (
            isinstance(odds, bool)
            or not isinstance(odds, (int, float))
            or not math.isfinite(odds)
            or not 0 <= odds <= 1
        ):
            raise _Bad("call-shape", "a call's odds must be a number from 0 to 1")
        if call["cost"] not in COSTS:
            raise _Bad("call-shape", f"a call's cost must be one of {' '.join(COSTS)}")
        if not isinstance(call["decided"], bool):
            raise _Bad("call-shape", "a call's decided must be true or false")
        if call["cost"] == UNTESTABLE and call["decided"]:
            raise _Bad("untestable-call-decided", f"the call {call['call'][:80]!r} is costly-untestable and was taken")
    return value


def _inputs(path: Path) -> dict:
    try:
        doc = json.loads((path.parents[2] / INPUTS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, IndexError):
        doc = None
    if not isinstance(doc, dict) or doc.get("mode") not in ("decide", "translate"):
        raise _Bad("advisor-file-shape", f"the step folder holds no readable {INPUTS_FILE}")
    return doc


def _tier(doc: dict) -> dict:
    """`doc` without its optional `tier` raise, once the raise holds."""
    if "tier" not in doc:
        return doc
    raised = doc["tier"]
    if not isinstance(raised, dict) or set(raised) != {"tier", "reason"} or raised["tier"] not in tiers.TIERS:
        raise _Bad("tier-shape", f"tier must be exactly tier (one of {' '.join(tiers.TIERS)}) and reason")
    if not isinstance(raised["reason"], str) or not raised["reason"].strip() or len(raised["reason"]) > QUESTION_MAX:
        raise _Bad("tier-shape", "a tier raise needs a non-empty reason")
    return {k: v for k, v in doc.items() if k != "tier"}


def _answer(doc: dict, inputs: dict) -> None:
    doc = _tier(doc)
    if set(doc) != {"kind", "text", "calls"}:
        raise _Bad("advisor-file-shape", "answer.json must have exactly the keys kind, text and calls")
    if doc["kind"] == "stop":
        raise _Bad("advisor-stops-run", "the advisor answered stop")
    if doc["kind"] not in (inputs.get("answer_kinds") or []):
        raise _Bad("answer-kind-not-taken", f"{str(doc['kind'])[:40]!r} is not a kind this stop takes")
    _text(doc["text"], "text", empty_ok=True)
    if any(not call["decided"] for call in _calls(doc["calls"])):
        raise _Bad("decided-with-open-call", "a decided answer left a call to the operator")


def _pairs(value, keys: tuple[str, ...], what: str, code: str = "advisor-file-shape") -> list[dict]:
    if not isinstance(value, list):
        raise _Bad(code, f"{what} must be a list")
    for item in value:
        if not isinstance(item, dict) or set(item) != set(keys):
            raise _Bad(code, f"each of {what} must have exactly the keys {' '.join(keys)}")
        for key in keys:
            if not isinstance(item[key], str) or not item[key].strip() or len(item[key]) > QUESTION_MAX:
                raise _Bad(code, f"each of {what} needs a non-empty {key}")
    return value


def _escalation(doc: dict, inputs: dict) -> None:
    doc = _tier(doc)
    if set(doc) != ESCALATION_KEYS:
        keys = " ".join(sorted(ESCALATION_KEYS))
        raise _Bad("advisor-file-shape", f"escalation.json must have exactly the keys {keys}")
    _text(doc["proposal"], "proposal", limit=QUESTION_MAX)
    reasons = _pairs(doc["reasons"], ("claim", "rests_on"), "the reasons", "reason-shape")
    if not 1 <= len(reasons) <= REASONS_MAX:
        raise _Bad("reason-shape", f"give one to {REASONS_MAX} reasons")
    if not _pairs(doc["alternatives"], ("option", "cost"), "the alternatives"):
        raise _Bad("advisor-file-shape", "alternatives must list at least one alternative")
    for finding in _pairs(doc["findings"], ("finding", "did", "why"), "the findings"):
        if finding["did"] not in DISPOSITIONS:
            raise _Bad("advisor-file-shape", f"a finding's did must be one of {' '.join(DISPOSITIONS)}")
    for key in ("why_not_self", "unsure"):
        _text(doc[key], key)
    if doc["needs"] not in NEEDS:
        raise _Bad("advisor-file-shape", f"needs must be one of {' '.join(NEEDS)}")
    if doc["reply_mode"] not in REPLY_MODES:
        raise _Bad("advisor-file-shape", f"reply_mode must be one of {' '.join(REPLY_MODES)}")
    if not isinstance(doc["records"], list):
        raise _Bad("advisor-file-shape", "records must be a list")
    for record in doc["records"]:
        _text(record, "a record", limit=200)
    if all(call["decided"] for call in _calls(doc["calls"])):
        raise _Bad("escalates-nothing", "the escalation leaves no call to the operator")


def _followup(doc: dict, inputs: dict) -> None:
    if inputs["mode"] != "translate":
        raise _Bad("followup-without-words", "a follow-up was written with no operator words to ask about")
    if set(doc) != {"explanation", "question"}:
        raise _Bad("advisor-file-shape", "followup.json must have exactly the keys explanation and question")
    _text(doc["explanation"], "explanation", empty_ok=True, limit=TEXT_MAX)
    _text(doc["question"], "question", limit=QUESTION_MAX)


CHECKS = {ANSWER_FILE: _answer, ESCALATION_FILE: _escalation, FOLLOWUP_FILE: _followup}


def check_file(path, run_dir=None):
    path = Path(path)
    judge = CHECKS.get(path.name)
    if judge is None:
        return "advisor-file-shape", f"{path.name} is not a file the advisor writes"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise _Bad("advisor-file-shape", f"{path.name} must hold one JSON object")
        judge(doc, _inputs(path))
    except _Bad as bad:
        return bad.code, bad.reason
    except (OSError, ValueError):
        return "advisor-file-shape", f"{path.name} is not readable JSON"
    return None
