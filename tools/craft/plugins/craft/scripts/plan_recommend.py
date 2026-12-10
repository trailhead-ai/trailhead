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

It reads records and writes only the brief. It imports neither plan_render nor plan_steps.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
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
_CRITICAL_LINE = re.compile(r"C[1-9][0-9]*\b[ \t]*:?[ \t]*([A-Za-z]+)", re.IGNORECASE)


def write_brief(runner, spec: str, run_dir) -> Path:
    inputs = json.loads((Path(run_dir) / plan_prepare.INPUTS_FILE).read_text(encoding="utf-8"))
    view = plan_view.read_plan(runner, spec)
    path = Path(run_dir) / INPUTS_FILE
    sp.write_json_atomically(str(path), {
        "parent": view["parent"], "title": view["title"], "value_claim": inputs["value_claim"],
        "covers": inputs["covers"], "criteria": inputs["criteria"], "view": view,
        "open_criticals": [c["id"] for c in view["criticals"] if c["disposition"] is None],
        "unanswered_questions": [q["id"] for q in view["questions"] if q["answer"] is None],
        "calls_made_alone": [d["id"] for d in view["calls"]],
        "fingerprint": plan_view.fingerprint(view)})
    return path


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
        if found is None or found.group(1).lower() not in plan_reply.VERBS:
            return "bad-critical-verb", f"a Critical line must read {plan_reply.CRITICAL_FORM}"
    return None
