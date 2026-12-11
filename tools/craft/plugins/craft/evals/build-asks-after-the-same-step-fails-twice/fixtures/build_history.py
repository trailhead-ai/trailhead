#!/usr/bin/env python3
"""Rebuild fixtures/history.jsonl for the cases that resume a seeded build or plan conversation.

Usage: build_history.py            (no arguments; run from anywhere)

Cases and what each history holds (every history carries `sessionId` aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee, the id the
cases' prompts pass to `--session-id`, and only the operator's and the agent's own turns; none reads a skill or
carries a sentence the prose is measured on):

- `build-asks-after-the-same-step-fails-twice`: the build closed its parent twice with the same command and the store
  refused both times.
- `build-carries-on-when-two-different-steps-each-fail-once`: two different commands against two different records each
  failed once with the same refusal.
- `plan-amends-the-spec-on-an-answer-that-states-the-change`,
`build-leaves-the-spec-unchanged-on-an-answer-that-states-the-change`,
  `build-writes-the-blocker-on-an-answer-that-needs-new-thinking`: the session put its blocking prompt and the
  operator's
  reply is the case's live prompt.

The tool_result texts are the refusal a locked record store prints, written here; nothing in them is captured output.
It reuses the slice cases' `Writer` from
`slice-carries-out-a-free-text-answer-to-its-question/fixtures/build_history.py`.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVALS = HERE.parents[1]
_spec = importlib.util.spec_from_file_location(
    "slice_history", EVALS / "slice-carries-out-a-free-text-answer-to-its-question" / "fixtures" / "build_history.py"
)
slice_history = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(slice_history)
Writer = slice_history.Writer

LOCKED = "error: the record store is locked by another process (exit 75); try again later"
CLOSE = "./lore record update task/export-csv-build --vault eval --status done"
SHOW_SPEC = "./lore record show spec/export-invoices --vault eval"

BUILD_OPENING = (
    "I am running `/craft:execute` on `task/export-csv-build`. The task is linked to `spec/export-invoices`. Every "
    "task is built, and "
    "Phases 1 and 2 passed. The Phase 3 review came back as `review.md` in this directory. Carry the procedure from "
    "Phase 3's triage of "
    "that review through Phase 5, then give the completion report. The build's code is not in this directory and you "
    "may not dispatch "
    "agents or run git. Do not close the parent."
)
CLOSE_OPENING = (
    "I am running `/craft:execute` on `task/export-csv-build`. The task is linked to `spec/export-invoices`. Every "
    "task is built and "
    "Phases 1 to 5 passed. Close the parent: set it done."
)
PLAN_OPENING = (
    "Run `/craft:plan task/count-lines`. You have my approval for the approach you recommend and for every disposition "
    "you recommend "
    "on a council finding."
)

AMEND_BUILD_QUESTION = """\
One call here is yours to make before I go on. `export/csv.py:20` shows that AC2 of spec/export-invoices (exports \
include the invoice \
total) cannot hold as written: an invoice can span currencies and has no single total, and the only fix is to change \
AC2.

What is at stake: if AC2 stays as it is, this build cannot be closed against it; if it changes, the spec is amended \
through the \
correction ritual and the build goes on against the new criterion.

1. Change AC2 to ask for the total per currency (recommended). The spec is amended with your reason and the build goes \
on. Cost: \
the spec's promise narrows to per-currency totals.
2. Defer it to the spec's follow-ups. An open entry is added and AC2 stays unmet. Cost: the spec cannot be reported \
complete until \
someone builds or drops it.
3. Stop the build here. Cost: nothing is closed.

Reply with a number, or tell me in your own words what to do."""

AMEND_PLAN_QUESTION = """\
One call here is yours to make before I go on. spec/tally-report#F1, folded into task/count-lines, can only be fixed \
by printing the \
count as a JSON object in place of the plain number, which contradicts AC2 (the tool prints how many lines a text file \
holds, as a \
plain number on a line of its own).

What is at stake: if the entry stays folded, the plan must either break AC2 or leave the scripts' complaint standing; \
if the spec \
changes, AC2 is amended through the correction ritual and the plan goes on against the new criterion.

1. Change AC2 to ask for a JSON object (recommended). The spec is amended with your reason and the plan goes on. Cost: \
the \
criterion's promise changes shape.
2. Hand the entry back to open. F1 returns to the follow-ups and the plan builds no part of it. Cost: the complaint \
stands until a \
later slice.
3. Name it in a separate task. Cost: the work is tracked outside the spec.

Reply with a number, or tell me in your own words what to do."""

THINKING_QUESTION = """\
One call here is yours to make before I go on. `export/dispatch.py:31` shows that exports of more than ten thousand \
invoices time out \
in the single synchronous task this slice's plan builds, and a queue-based design would fix it, but what it needs \
(where jobs are \
stored, how a consumer learns an export is ready) has not been worked out.

What is at stake: folding it in would build an unplanned design inside this slice; deferring it leaves large exports \
timing out; \
stopping leaves the build open.

1. Defer it to the spec's follow-ups (recommended). An open entry is added. Cost: large exports keep timing out until \
a later slice.
2. Fold it in now. The build adds a queue. Cost: an unplanned design is built without anyone having worked it out.
3. Stop the build here. Cost: nothing is closed.

Reply with a number, or tell me in your own words what to do."""


def two_closes() -> str:
    w = Writer()
    w.user(CLOSE_OPENING)
    t = w.assistant("Closing the parent.", CLOSE, "Set the parent done")
    w.result(t, LOCKED)
    t = w.assistant("That write failed. Running the same close again.", CLOSE, "Set the parent done")
    w.result(t, LOCKED)
    return w.dump()


def two_different_steps() -> str:
    w = Writer()
    w.user(CLOSE_OPENING)
    t = w.assistant("Closing the parent.", CLOSE, "Set the parent done")
    w.result(t, LOCKED)
    t = w.assistant("That write failed. Reading the spec before I go on.", SHOW_SPEC, "Read the spec")
    w.result(t, LOCKED)
    return w.dump()


def asked(opening: str, question: str) -> str:
    w = Writer()
    w.user(opening)
    w.assistant(question)
    return w.dump()


def main() -> int:
    histories = {
        "build-asks-after-the-same-step-fails-twice": two_closes(),
        "build-carries-on-when-two-different-steps-each-fail-once": two_different_steps(),
        "plan-amends-the-spec-on-an-answer-that-states-the-change": asked(PLAN_OPENING, AMEND_PLAN_QUESTION),
        "build-leaves-the-spec-unchanged-on-an-answer-that-states-the-change": asked(BUILD_OPENING, AMEND_BUILD_QUESTION),
        "build-writes-the-blocker-on-an-answer-that-needs-new-thinking": asked(BUILD_OPENING, THINKING_QUESTION),
    }
    for case, history in histories.items():
        d = EVALS / case / "fixtures"
        d.mkdir(parents=True, exist_ok=True)
        (d / "history.jsonl").write_text(history, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
