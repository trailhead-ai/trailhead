#!/usr/bin/env python3
"""Gauntlet settle: the confirmed write of the spec review.

    write(run_root, view=, vault=, shown=, runner=, ledger=None) -> (outcome, fields)

Only a confirmation writes, and what it writes is what the confirm stop showed. `view` is what the confirm stop is
built from (`gauntlet_render.confirm_view`: the design changes, the stored settlements, the spec as it reads now and the
revision the direction stop recorded), `shown` the confirm message the log says was displayed. The write is built by
`gauntlet_writeplan.build`, the function that built that message, over the same files, so the body written carries
exactly the edits and decision entries the operator was shown. The outcomes:

    written   the spec holds the confirmed body: it was written now, or an earlier run of this step had written it, or
              the confirmed edits change nothing (a risk accepted, a change disputed or left open writes no edit). Field
              `revision`: the spec's revision afterwards.
    open      a design change is open or needs a reason, so confirmation is refused and nothing is written (`changed`
              names them as `design change N`). The stop is asked again.
    stale     nothing is written and the stop is asked again: the spec changed after the stop was shown
              (`stale-spec`), an accepted design change's edit no longer applies, its before text being gone or found
              more than once (`edit-no-longer-applies`), or someone changed the spec after an earlier run of this step
              began its write (`spec-changed-after-write-began`). `changed` names the design changes whose edits no
              longer apply as `design change N`; the list is empty when the spec changed in a part no edit touches.
    refused   nothing is written and the stop is asked again, now showing what the run holds: the message `build` makes
              from the run's files now is not the one shown (`shown-message-changed`: a settlement or an edit changed
              on disk after the display, down to one character), or the edits would leave a decision landing pointing
              at nothing (`write-blocked`). A changed message is confirmed only by approving the new one.

A write lore rejects or reports as failed is decided by reading the spec again: a body equal to the confirmed one
landed, a revision other than the base is someone else's change (stale), and otherwise nothing landed and the step fails
with `spec-write-failed` (exit 2, no retry here; a re-run of the step resumes through the ledger). Every write is
recorded in the run's write ledger (gauntlet_ledger.py) before it is made and after it lands, so a crash between the
write and its record neither repeats the write nor strands a half-changed spec.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import gauntlet_ledger  # noqa: E402
import gauntlet_writeplan as gw  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

WRITE = "direction"


def write_name(recorded: str) -> str:
    """The ledger name of the direction write built over the revision the direction stop recorded: each round of the
    direction is its own write, so a landing of an earlier round never answers for the one being built now."""
    return f"{WRITE}@{recorded}"
REMEDIES = {
    "design-changes-open": "settle each open design change in your own words, or say to leave it open, then confirm",
    "stale-spec": "nothing was written; stop here and start the review again over the spec as it reads now",
    "edit-no-longer-applies": "nothing was written; stop here and start the review again over the spec as it reads now",
    "spec-changed-after-write-began": "nothing was written; the spec was changed by someone else after the write "
                                      "began, so stop here and start the review again",
    "shown-message-changed": "nothing was written; what the run holds no longer matches what you were shown, so stop "
                             "here and start the review again",
    "write-blocked": "nothing was written; the edits would leave a decision pointing at nothing, so settle those "
                     "design changes differently",
}
OUTCOME_OF = {
    "design-changes-open": "open", "stale-spec": "stale", "edit-no-longer-applies": "stale",
    "spec-changed-after-write-began": "stale", "shown-message-changed": "refused", "write-blocked": "refused",
}
_NOTICE_SECTION = re.compile(rf"\A((?:[^\n]*\n){{4}}\n)## {re.escape(gw.HEAD_NOTICE)}\n\n.*?\n\n(?=## )", re.S)


def _without_notice(message: str) -> str:
    """`message` without its "What just happened" section, the one part of a confirm message that is about the last
    answer and not about what will be written."""
    return _NOTICE_SECTION.sub(r"\1", message, count=1)


def _numbers(numbers) -> list[str]:
    return [f"design change {n}" for n in numbers]


def _outcome(code: str, changed=()) -> tuple[str, dict]:
    fields = {"reason-code": [code], "remedy": [REMEDIES[code]]}
    if changed:
        fields["changed"] = list(changed)
    return OUTCOME_OF[code], fields


def _reread(runner, spec: str, vault: str) -> tuple[str, str]:
    read = sp.read_spec(runner, spec, vault)
    return read.body, read.revision


def write(run_root, *, view: dict, vault: str, shown: str, runner, ledger=None):
    ledger = ledger or gauntlet_ledger.Ledger(run_root)
    spec_id = f"spec/{view['spec']}"
    name = write_name(view["recorded"])
    state = ledger.decide(name, view["body"], view["revision"])
    if state == gauntlet_ledger.LANDED:
        if not ledger.is_recorded_landed(name, view["body"]):
            ledger.landed(name, view["revision"], view["body"])
        return "written", {"revision": [view["revision"]]}
    if state == gauntlet_ledger.STALE:
        return _outcome("spec-changed-after-write-began")
    plan = gw.build(**{**view, "notice": ()})
    if plan.unapplied or view["recorded"] != view["revision"]:
        unapplied = gw.build(**{**view, "notice": (), "recorded": view["revision"]}).unapplied
        return _outcome("edit-no-longer-applies" if plan.unapplied else "stale-spec", _numbers(unapplied))
    if plan.open:
        return _outcome("design-changes-open", _numbers(plan.open))
    if _without_notice(shown) != plan.message:
        return _outcome("shown-message-changed")
    if plan.blocked:
        return _outcome("write-blocked", plan.blocked)
    if plan.body == view["body"]:
        return "written", {"revision": [view["revision"]]}
    ledger.intent(name, view["revision"], plan.body)
    done = sw.write_record(runner, sw.update_argv(spec_id, vault, view["revision"]), plan.body)
    if done is None or done.returncode != 0:
        try:
            sw.refuse_if_base_rejected(done)
        except Refusal as refused:
            raise StepFailed(refused.reason_code, "no write landed (0 of 1): " + str(refused)) from None
        now_body, now_revision = _reread(runner, view["spec"], vault)
        if gauntlet_ledger.digest(now_body) != gauntlet_ledger.digest(plan.body):
            if now_revision != view["revision"]:
                return _outcome("spec-changed-after-write-began")
            raise StepFailed("spec-write-failed", "the spec was not written: 0 of 1 writes landed")
    revision = _reread(runner, view["spec"], vault)[1]
    ledger.landed(name, revision, plan.body)
    return "written", {"revision": [revision]}
