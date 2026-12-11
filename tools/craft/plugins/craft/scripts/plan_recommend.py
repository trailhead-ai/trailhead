#!/usr/bin/env python3
"""Plan recommend: the brief the recommend step's worker reads, and the shape check on the recommendation it writes.

    write_brief(runner, spec, run_dir)   writes `recommend-inputs.json` (INPUTS_FILE) into the run directory,
                                         atomically with mode 0600, and returns its path
    shape_problem(recommendation)        None when the recommendation holds, else (reason-code, reason)

`recommend-inputs.json` holds exactly these keys (INPUT_KEYS):

    parent               the bare parent task name
    title                the parent's title
    value_claim          the slice's value claim, from `plan-inputs.json`
    covers               the criterion ids the slice covers, from `plan-inputs.json`
    criteria             {ACn: the criterion's own words} for those ids, from `plan-inputs.json`
    view                 the plan view (plan_view.read_plan): tasks, calls, questions, Criticals, downgrades,
                         narrowing and the council-pending mark
    open_criticals       ids of the Criticals with no disposition
    unanswered_questions ids of the parked questions with no answer
    calls_made_alone     ids of the calls the designer made alone
    fingerprint          plan_view.fingerprint(view): the recommendation file must carry it, so the judge can tell a
                         recommendation made on this plan state from one made on an earlier one

The recommendation file is one JSON object with exactly these keys (RECOMMENDATION_KEYS):

    fingerprint   str    the brief's `fingerprint`, 64 lowercase hex digits
    kind          str    the recommended move: approve, council, revise, answer or override (KINDS)
    reason        str    why, one line
    reply         null | str   one reply line in the plan stop's grammar (plan_reply): required for revise, answer
                               and override, null for approve and council
    criticals     list[str]    one line per Critical, `C<n> accept|dispute|fix <words>`; only the verb is checked here

Every string is non-empty, one line of at most MAX_LINE_BYTES bytes of UTF-8, with no control or separator character
and no credential-like text (the detector plan_shape uses: gate_plumbing.safe_keeping_paths over criterion_gate's
scrub, so a file path in a line is kept). The fingerprint is held to its own shape and not scanned.

Reason-codes: wrong-type, missing-key, extra-key, unknown-kind, reply-missing, reply-unexpected, unsafe-line,
too-long, credential-like, bad-critical-verb. shape_problem never raises. The worker's report check asks only for a
JSON object; the render-time judge applies shape_problem, so a malformed file never stops a run short of the stop.

    judge(recommendation, view, blockers=None, council_offered=None)
        what may be shown for the stored recommendation against the current plan view

`judge` is pure. It returns a `Judged` (frozen):

    move        None, or {"kind", "reason", "reply"} copied from the recommendation: the move that may be shown
    criticals   the Critical lines that may be shown, in the recommendation's order
    not_shown   [(reason-code, one-line reason)] for everything not shown, move first then each dropped Critical line

A recommendation that fails shape_problem shows nothing: move None, no Critical lines, and its shape code the one
reason. Move refusals: stale (the fingerprint is not plan_view.fingerprint(view)), approve-blocked-pending,
approve-blocked-unreviewed, approve-blocked-critical, approve-blocked-question (the first blocker that holds; those the
view shows are derived from it, and a caller that holds the record body passes plan_approve.blockers(body, labels) as
`blockers` so approve is never shown where the approve step would refuse, a plan with no council pass included),
council-not-pending (a council move where the stop offers no council run: `council_offered`, which the caller passes
as the stop's own condition, or, when it passes none, a plan that is council-pending), answer-target (the reply is
not one answer to an unanswered question), override-target (not one override of a call the worker made),
revise-reply (not a change, or a `fix` line for an open Critical, or the reply does not parse). Critical-line drops:
critical-not-open (the Critical is settled or unknown), critical-line-unparsable (plan_reply does not read the line as
one Critical line, or the id and verb it parses differ, case aside, from the ones the line states). The Critical
lines are judged against the current view whether or not the move is shown, and the move whether or not the lines
are.

It reads records and writes only the brief. It imports neither plan_render nor plan_steps.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import plan_prepare  # noqa: E402
import plan_reply  # noqa: E402
import plan_view  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import safe_keeping_paths  # noqa: E402

INPUTS_FILE = "recommend-inputs.json"
INPUT_KEYS = (
    "parent", "title", "value_claim", "covers", "criteria", "view", "open_criticals", "unanswered_questions",
    "calls_made_alone", "fingerprint",
)
RECOMMENDATION_KEYS = ("fingerprint", "kind", "reason", "reply", "criticals")
KINDS = ("approve", "council", "revise", "answer", "override")
REPLY_KINDS = ("revise", "answer", "override")
MAX_LINE_BYTES = 1000
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_CRITICAL_LINE = re.compile(r"(C[1-9][0-9]*)\b[ \t]*:?[ \t]*([A-Za-z]+)", re.IGNORECASE)


def write_brief(runner, spec: str, run_dir) -> Path:
    inputs = json.loads((Path(run_dir) / plan_prepare.INPUTS_FILE).read_text(encoding="utf-8"))
    view = plan_view.read_plan(runner, spec)
    path = Path(run_dir) / INPUTS_FILE
    brief = _scrubbed({
        "parent": view["parent"], "title": view["title"], "value_claim": inputs["value_claim"],
        "covers": inputs["covers"], "criteria": inputs["criteria"], "view": view,
        "open_criticals": _open_criticals(view),
        "unanswered_questions": [q["id"] for q in view["questions"] if q["answer"] is None],
        "calls_made_alone": [d["id"] for d in view["calls"]]})
    brief["fingerprint"] = plan_view.fingerprint(view)
    sp.write_json_atomically(str(path), brief)
    return path


def _scrubbed(value):
    """`value` with every string through the credential scrub; the fingerprint is taken on the unscrubbed view."""
    if isinstance(value, str):
        return safe_keeping_paths(value)
    if isinstance(value, list):
        return [_scrubbed(v) for v in value]
    if isinstance(value, dict):
        return {k: _scrubbed(v) for k, v in value.items()}
    return value


def _line(value, where: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or not value.strip():
        return "wrong-type", f"{where} must be a non-empty string"
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in value):
        return "unsafe-line", f"{where} must be one line with no control or separator character"
    if len(value.encode("utf-8")) > MAX_LINE_BYTES:
        return "too-long", f"{where} is over {MAX_LINE_BYTES} bytes"
    if safe_keeping_paths(value) != value:
        return "credential-like", f"{where} carries a credential-like string"
    return None


def shape_problem(recommendation) -> tuple[str, str] | None:
    if not isinstance(recommendation, dict):
        return "wrong-type", "the recommendation must be a JSON object"
    missing = [k for k in RECOMMENDATION_KEYS if k not in recommendation]
    if missing:
        return "missing-key", f"the recommendation lacks {', '.join(missing)}"
    extra = sorted(str(k) for k in recommendation if k not in RECOMMENDATION_KEYS)
    if extra:
        return "extra-key", f"the recommendation has the unknown keys {', '.join(extra)}"
    fingerprint, kind = recommendation["fingerprint"], recommendation["kind"]
    if not (isinstance(fingerprint, str) and _FINGERPRINT.fullmatch(fingerprint)):
        return "wrong-type", "fingerprint must be 64 lowercase hex digits"
    if not isinstance(kind, str):
        return "wrong-type", "kind must be a string"
    if kind not in KINDS:
        return "unknown-kind", f"kind must be one of {', '.join(KINDS)}"
    problem = _line(recommendation["reason"], "reason")
    if problem:
        return problem
    reply = recommendation["reply"]
    if kind in REPLY_KINDS:
        if reply is None or reply == "":
            return "reply-missing", f"a {kind} move needs one reply line"
        problem = _line(reply, "reply")
        if problem:
            return problem
    elif reply is not None:
        return "reply-unexpected", f"a {kind} move carries no reply"
    criticals = recommendation["criticals"]
    if not isinstance(criticals, list):
        return "wrong-type", "criticals must be a list"
    for line in criticals:
        problem = _line(line, "a Critical line")
        if problem:
            return problem
        found = _CRITICAL_LINE.match(line)
        if found is None or found.group(2).lower() not in plan_reply.VERBS:
            return "bad-critical-verb", f"a Critical line must read {plan_reply.CRITICAL_FORM}"
    return None


@dataclass(frozen=True)
class Judged:
    move: dict | None = None
    criticals: list = field(default_factory=list)
    not_shown: list = field(default_factory=list)


def judge(
    recommendation, view: dict, blockers: dict | None = None, council_offered: bool | None = None
) -> Judged:
    problem = shape_problem(recommendation)
    if problem:
        return Judged(None, [], [problem])
    not_shown = []
    open_ids = set(_open_criticals(view))
    refusal = _move_refusal(recommendation, view, blockers, open_ids, council_offered)
    if refusal:
        not_shown.append(refusal)
    kept = []
    for line in recommendation["criticals"]:
        dropped = _critical_refusal(line, open_ids)
        if dropped:
            not_shown.append(dropped)
        else:
            kept.append(line)
    move = None if refusal else {k: recommendation[k] for k in ("kind", "reason", "reply")}
    return Judged(move, kept, not_shown)


def _open_criticals(view: dict) -> list[str]:
    return [c["id"] for c in view["criticals"] if c["disposition"] is None]


def _move_refusal(
    recommendation: dict, view: dict, blockers: dict | None, open_criticals: set, council_offered: bool | None = None
) -> tuple[str, str] | None:
    if recommendation["fingerprint"] != plan_view.fingerprint(view):
        return "stale", "the plan changed after the recommendation was made"
    kind = recommendation["kind"]
    held = blockers or {}
    if council_offered is None:
        council_offered = bool(view["pending"] or held.get("pending"))
    if kind == "council" and not council_offered:
        return "council-not-pending", "the plan is not council-pending, so the stop offers no council run"
    if kind == "approve":
        if view["pending"] or held.get("pending"):
            return "approve-blocked-pending", "the council has not reviewed the plan yet"
        if held.get("unreviewed"):
            return "approve-blocked-unreviewed", "no council review is recorded for the plan"
        if open_criticals or held.get("critical"):
            return "approve-blocked-critical", "a Critical has no disposition"
        if held.get("question") or any(q["answer"] is None for q in view["questions"]):
            return "approve-blocked-question", "a parked question has no answer"
    if kind not in REPLY_KINDS:
        return None
    reply = plan_reply.parse(recommendation["reply"])
    if reply.problems:
        return ("revise-reply" if kind == "revise" else f"{kind}-target"), "the reply does not parse"
    if kind == "answer":
        open_questions = {q["id"] for q in view["questions"] if q["answer"] is None}
        if not _only(reply, "answers") or not set(reply.answers) <= open_questions:
            return "answer-target", "the reply is not an answer to an unanswered question"
    elif kind == "override":
        if not _only(reply, "overrides") or not set(reply.overrides) <= {d["id"] for d in view["calls"]}:
            return "override-target", "the reply is not an override of a call the worker made"
    elif not _revises(reply, open_criticals):
        return "revise-reply", "the reply is neither a change nor a fix for an open Critical"
    return None


def _only(reply, store: str) -> bool:
    others = {"answers", "overrides", "changes", "criticals"} - {store}
    return bool(getattr(reply, store)) and not any(getattr(reply, o) for o in others)


def _revises(reply, open_criticals: set) -> bool:
    if reply.answers or reply.overrides:
        return False
    if reply.criticals:
        return all(c.verb == "fix" and c.id in open_criticals for c in reply.criticals)
    return bool(reply.changes)


def _critical_refusal(line: str, open_ids: set) -> tuple[str, str] | None:
    unparsable = "critical-line-unparsable", f"a Critical line does not read as {plan_reply.CRITICAL_FORM}"
    found = _CRITICAL_LINE.match(line)
    parsed = plan_reply.parse(line).criticals
    if len(parsed) != 1:
        return unparsable
    stated = found.group(1).upper()
    if (parsed[0].id, parsed[0].verb) != (stated, found.group(2).lower()):
        return unparsable
    if stated not in open_ids:
        return "critical-not-open", f"{stated} is settled or not in the plan"
    return None
