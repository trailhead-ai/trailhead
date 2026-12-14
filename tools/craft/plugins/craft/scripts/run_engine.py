#!/usr/bin/env python3
"""The run engine: names a ritual's next action from the event log and records every step it takes.

    run_engine.py next     --steps FILE [--task T]
    run_engine.py returned --steps FILE --branch B --attempt N --worker-id ID     (--branch oneoff: no --attempt)
    run_engine.py resume   [--run R] [--confirm]
    run_engine.py answer   --steps FILE --kind KIND --file F [--outcome O]     (KIND: one of ANSWER_KINDS)
    run_engine.py words    --steps FILE --file F     (the operator's own words at a stop the advisor handed them)
    run_engine.py decide   --option N --basis operator|recommendation|session
    run_engine.py oneoff   --file F [--role R]     (R must be oneoff-worker, the default; see below)

Every command takes --repo (default: the current directory), --vault (the vault root holding events/;
default: the personal vault) and --run (default: the one open run here). The operator session's id, stored
with every event, comes from the same `trailhead worker usage --session --json` call as its running total
(`unknown` when that call gives none); there is no --session-id. A session drives a run by calling these and
doing only what `next` says: the engine reads the run's log, runs every script step itself, and stops at the
first action that needs the session or the operator. It never edits the log and never decides anything the
step file does not.

`next_action(history, stepfile, records=None)` is the pure core: it maps the run's events to the next action
for any ritual. Its kinds: `worker`, `ask`, `script-run`, `park`, `end` and `adopt`, each with a `phase`
(`begin`: the step is not entered yet; `retry`, `dispatch`, `resume`, `run`, `present`, `waiting`,
`entered`). `next` performs every phase it can (entering steps through run_dir.py, running scripts,
starting a retry), then prints one JSON object, the first action the session must take:

    worker  {"action": "worker", "run", "step", "seq", "branch", "attempt", "agent", "model", "retry",
             "dispatch": <the object `trailhead worker dispatch` returned>, "procedure": <the abs paths of
             the files the step's `procedure` names, in order>, "inputs": {"run_dir", "attempt_dir",
             "step_file", "report_file", "full_report", "item" (a loop body only), "answer_file" and
             "answer_kind" and "answer_history" (after an answer), "previous_failure" (a retry after a failed attempt:
             {"reason_code", "remedy", "detail"}, the remedy from run_dir.remedy_for or null, the detail the
             step's file check gave when it refused the file (its own message, scrubbed, at most 400 characters)
             or null)},
             "outcomes", "success", "requires", "resumed"}
    workers {"action": "workers", "run", "step", "seq", "branches": [one object per branch still to be run, in
             the step's declared order: "branch", "attempt", "agent", "model", "retry", "resumed", "dispatch",
             "procedure", "inputs" (as for `worker`)], "outcomes", "success", "requires"}
    ask     {"action": "ask", "run", "step", "seq", "message_file": <abs path of the rendered message>,
             "outcomes": [...], "answer_kinds": [the outcome names that are answer kinds, and `stop`;
             `answers` too for a questions-form ask], "questions" (a questions-form ask only), and at a stop
             with an advisor "advisor" (`escalated`, `followup`, `capped` or `failed`) and "answer_with"
             (`words`: pass the operator's own words with `words`; `kinds`: answer by kind)}
    park    {"action": "park", "run", "step", "reason": <reason-code>, "role" (dispatch-refused), "message"}
    end     {"action": "end", "run", "step", "closed", "parent", "closed_stuck", "continue", "handoff", "report",
             "message", "calls" (only when the stop advisor made any: one line per call, in order)};
             `parent`, `closed_stuck` and `continue` come from the `<step>-result.json` the last script step left
             in the run directory (read before the run closes): the created, adopted or approved parent, or
             null, the parents it closed because only a manual check kept them open, and (an approved result
             only) the command's name its `continue` field gave, such as `execute`, else null. `handoff` is the
             one command to hand the operator, built here: `/portage:pull_request create` when the result's
             outcome is `unshipped` and its parent is a name-shaped `task/...`; `/craft:distill spec/NAME` when
             the finish step's result recorded `complete`, NAME being the run's own spec; else null. When that result's
             outcome is `refused` or `stale`, `message` also says which step ended the run that way, with the
             result's `reason-code`, `changed` and `remedy` lines (scrubbed, each at most 400 characters), so a run
             a script stopped never closes without saying why. `report` is every line of that result's `report`
             field joined by a newline, in order, or null when it has none, a value is not a text, or any value
             holds a control, format or line/paragraph-separator character
    adopt   {"action": "adopt", "run", "step", "parent", "disagreement", "message"}

A stop with an advisor (an ask step that declares `advisor`, see steps.py) is entered with two branches,
`ask` and `advisor`. `next` renders the stop as any ask, then starts the advisor (a `worker` action on
branch `advisor`) before the operator sees it. The stop's kind (the advisor's `kind` in the step file,
`judgment` when undeclared) sets how it runs, per ADVISOR_RUNS: a `direction` or `judgment` stop on `fable`
at effort `high`, a `routing` stop on `sonnet` at effort `low`. The action carries `model`, `effort` and
`says`, the one line the session says while the advisor works (the step file's `says`, else "The advisor is
weighing the <step> stop before it reaches you."). `inputs.advisor_inputs` names the
`advisor-inputs.json` the engine wrote into the step folder: the stop, `stop_kind`, its message, `mode` (`decide`, or
`translate` once the operator has given words at this visit), the answer kinds it may use (never `stop`),
the operator's words at this visit and its own earlier questions. Its report names `decided`, `escalated` or
`followup`, each with one file checked by advisor_check.py. A decided answer is recorded by the engine itself as
an `operator-answer` with `answeredby` `advisor` (or `operator`, with the path and hash of the operator's
words, when it wrote the answer from them), and the run routes on it with no stop shown. An escalation or a
follow-up is shown to the operator above the stop's own message, with `answer_with` `words`; `words` stores
what the operator says and the next `next` starts a new advisor attempt on it. The advisor answers one stop by
itself at most ADVISOR_ANSWER_CAP times between two answers of the operator's; past that the stop goes to the
operator first (`capped`). An advisor whose retries are over hands the stop to the operator to answer by kind
(`failed`); it never blocks a task. Every call the advisor's valid files list is a line of `advisor-calls.jsonl`
in the run directory, rewritten from the log whenever an advisor answer is recorded or shown, and the `end`
action carries them as `calls`. A stop entered before its step file named an advisor waits on the operator as
any ask does.

A worker step that declares `branches` (see steps.py) is a group. `next` enters it once, with every branch
started (`run_dir.py begin --branches`), and prints one `workers` action; the session starts every branch's worker
from it in one message and then calls `returned --branch B --attempt N --worker-id ID` once per branch (N the
attempt the action printed for that branch), each checked alone. While
some branch is still open `next` prints a `workers` action naming only the branches still open (`resumed`), and the
step has no outcome. A branch whose first attempt fails is retried on its own (on the stronger model when that
attempt ran on Sonnet) and the run parks with `second-failure` and `branch` naming it once the branch's failures end
its retries (the park rule below), while the other branches' reports stand. Once every branch has a valid report the
step's outcome is the first outcome in the
step's declared order that some branch reported and that is not a success outcome, else the first success outcome in
declared order that some branch reported. The worker guard is keyed on the agent, so one agent owns one branch: the
step loader refuses a group step whose branches name one agent (`branches-share-agent`).

`script-run` is never printed: the engine runs the step's script itself. A script is a file in the scripts
directory named `<name>.py`; it is run as `python <script> --repo R --run RUN --step S --spec SPEC
[--vault V]` and prints, as the last line of its stdout, `{"outcome": O}` (a loop adds `"item": NAME` for
`item`). Each run is a `preparation-step` event. A script that fails or prints anything else parks the run
(`script-failed`) with its step left to run again.

An ask step may name a `render` script, run with the same argv; its whole stdout is the ask's message file in
place of the generic message. A render that exits non-zero or prints nothing parks the run the same way
(`script-failed`, logged as a `preparation-step`), asks nothing, and runs again at the next `next`.

An ask step with `form: "questions"` has a render script that prints one JSON object, `{"message": TEXT,
"questions": [{"id": NAME, "question": TEXT, "options": [TEXT, ...]}]}`: 1 to 4 questions with unique
name-shaped ids, each question at most QUESTION_MAX_CHARS and 2 to 4 distinct options of at most
OPTION_MAX_CHARS, no other keys, and no control, format (bidi override, zero-width) or line/paragraph
separator character in an id, question or option (the message may hold newline and tab but no other); an
option has no leading or trailing whitespace and options are distinct after NFC normalisation.
`validate_questions` checks it and names the broken rule by a fixed code (`questions-not-json`,
`questions-keys`, `questions-message-empty`, `questions-message-control`, `questions-empty`,
`questions-too-many`, `question-keys`, `id-bad`, `id-control`, `id-duplicate`, `question-empty`,
`question-too-long`, `question-control`, `options-too-few`, `options-too-many`, `option-empty`,
`option-too-long`, `option-control`, `option-whitespace`, `option-duplicate`, `text-unencodable`). A document
that breaks one parks `script-failed` as a failing render does, with the code on the `preparation-step`'s
`reason` and in the park message. An ask file that cannot be written parks with `ask-file-unwritable`: any
error writing it, whether a symlink (not followed), a FIFO (not blocked on), a file that is not a regular
file, or a failed write; its park message names the step directory, not a script. A valid one writes
`message` to `ask.md` and the questions to `questions.json` in the
step directory (both O_NOFOLLOW; questions.json is fsynced before the `ask` event), and the `ask` event
carries `questionspath` and `questionssha` beside the message's. The ask action carries `questions`. A later
`next` while the ask waits reads `questions.json` back through `read_questions`, which checks it against the
event's hash and refuses `questions-changed` when it does not match or cannot be read; it does not render again.

A worker started by the operator's answer (the step before it, script steps aside, was an ask that has an
answer) gets two more inputs: `answer_file`, the absolute path of the stored words, and `answer_kind`, the
answer's kind. Those two name the latest answer. A worker also gets `answer_history`, the list of every answer the
operator stored before the step, oldest first, each `{answer_file, answer_kind}`, and no key when none was stored.

A single worker step may carry `on_failure`, the name of another step (steps.py refuses a name that is no step, a
group step and a step that is not a worker). When the step's failed attempts end its retries (`_parks_after`, the
rule that otherwise parks `second-failure`), `next` routes to that step as it would for a reported outcome, and
`returned` blocks no task: its output carries `route` (the step name) and no `blocked`, and its message says the
run goes on to that step and to run next. The role's latest blocking denial, when there is one, is named in the message,
carried as `denial` and stored under `failure-denials/` (worker_guard.stored_failure_denial) for the step's reader.
The count of failed attempts belongs to one visit of the step, so a
later visit to the worker starts again at attempt 1. A step without the field parks as before.

Park reason-codes: `dispatch-refused` (`trailhead worker dispatch` offers no ordinary worker for the role),
`second-failure` (the failed attempts at a step, or at one branch of a group step, ended its retries: a failure is
repairable when its reason-code is a report-format one, REPAIRABLE_REASONS, or its attempt-verdict carries a `detail`
because a step file check refused a required file; FAILURES_BEFORE_PARK unrepairable failures park the step, and so
do MAX_FAILED_ATTEMPTS failures of any kind; an interrupted attempt, one a dead session left without a report, is
no failure and counts toward neither, so a run cut off again and again keeps retrying; the park action carries
`attempts`, the count of attempts made),
`agent-retired` (a
branch's open attempt was started as an agent the step file no longer names for that branch; `role` is the started
agent), `loop-cap` (a loop script returned `item` more than the step's `item_limit` times, ITEM_CAP when the step sets
none; the park action carries `limit`), `step-visit-cap` (a step outside a loop was reached STEP_VISIT_CAP times since
the last operator answer in the log), `script-failed`, `operator-stopped` (a stop answer the step has no outcome for),
`no-route` (an outcome the step does not lead anywhere for) and `unknown-step`. A park is derived from the log each
time and is not an event of its own. The `second-failure` and `agent-retired` messages also name the latest denial
that blocked a call of the parked role, as the worker guard recorded it in the run directory
(`worker_guard.latest_denial`), when there is one.

A one-off (`oneoff`) starts `oneoff-worker` as an ordinary subagent only, never a fork, so the worker guard sees
its role (a fork's hook payload does not carry it); where the harness offers no ordinary dispatch (or returns a dispatch
of any other kind) the run parks `dispatch-refused`, with nothing recorded. A second one-off while one is open at the
step visit (more `worker-started` than `worker-finished` events on the oneoff branch, see `open_oneoffs`) is refused
`oneoff-already-open`; the dispatch is made before the run lock is taken, and the open check, the brief, the denial
mark and the `worker-started` event all happen under one hold of the lock. Only `oneoff-worker` is accepted as the role:
a --role whose tools line grants any tool other than Read, Grep and Glob (Bash, Monitor, a write tool or a web tool
included) is refused `oneoff-role-not-read-only`, and any other role is
refused `oneoff-role-not-oneoff-worker`. The one-off answers in
its final message and has no report; `returned --branch oneoff` records its usage and names the worker guard's latest
blocking denial of that role in the run directory, when there is one.

Resume (`resume [--run R] [--confirm]`) is how a fresh session takes up an open run whose session stopped: use it
first, before `next`, whenever a run is open and nothing in this session started it. By default it is a preview
and writes nothing; `--confirm` is the only way it writes, and what it then records is exactly the `settlements`
it listed: a verdict for each worker attempt the dead session left open, the outcome of a valid report that has
none, and the close of a one-off that never returned. It never starts a worker, runs a script, writes an ask or an
answer, retries an attempt, or names the step to go on with: that is `next`, which it hands over to (`then`
`next`). It prints exactly one JSON object with the keys of `resume_output`: action
(`none` when no run is open here, `choose-run` when more than one is and none is named, else `resume`), run,
confirmed (true only when --confirm was passed, and then the settlements were recorded), runs (the open runs as {run,
ritual, spec, since_seconds}, filled for `choose-run`), since_seconds (read before anything is written), steps_file
(`skills/<ritual>/steps.json` of the ritual the run-opened event recorded, so the session passes no --steps),
standing, settlements ({kind, branch, attempt, verdict, reason, outcome} with the fields that do not apply null;
kind is `verdict`, `outcome` or `oneoff`), then (`stop`, `confirm` or `next`) and message. `none` and `choose-run` exit
0 and write nothing to the log. Going on refuses `run-closed` for a closed run, `unsafe-value` for a ritual that is not
step-name-shaped and `steps-file-missing` (the reason names the file) for a ritual with no steps file; a run held by
another host is refused `not-run-holder` as the other commands refuse it.

Resume settles before it describes. `settlement_plan` lists, for each worker branch of the run's current step (a
group step branch by branch) whose attempt is open and whose worker was started, the verdict `run_dir.py check
--dry-run --context resume` says it would record: a valid report is `valid` (and carries the outcome of its report),
a missing one `interrupted` (`report-missing`), an invalid one `failed` with its reason. An attempt never dispatched
and a branch waiting on the operator are left alone. Without --confirm resume writes nothing: it prints that plan
as `settlements` with `then` `confirm`. With --confirm `record_settlements` records each planned verdict through
`run_dir.py check --context resume` with no lock held (check takes the run lock itself and the lock is not
re-entrant), which judges the attempt as it is at that moment and refuses one that already has a verdict
(`attempt-not-open`) or was retried since (`stale-attempt`); resume reads either as already settled and skips it. The
`report-outcome` of a valid verdict is then recorded by `record_outcome`, which takes the run lock, re-reads the log
inside it, skips an outcome already recorded for the attempt and otherwise writes it as `returned` does; only that
re-read and write happen under the lock. When the report no longer matches the verdict by then, that item is settled
as a `failed` `report-changed` attempt (as below) and the loop goes on with the items after it. `settlements` then lists
what was recorded, and `then` is `next`. Only `next` names the step to go on with, and it never settles anything,
because it also runs while a worker still works.

Resume then says where the run stands. `standing` is at most five plain lines built by `Engine.standing` from the
run state, the settlements and `next_action` only, never from a report, answer or record body: ritual and spec, the
step, what the run waits on or what was cut off, how long since the last event (`since_seconds`, taken before any
write) and, only without --confirm and with settlements to record, how many verdicts and outcomes are still to be
confirmed. The line about what comes next is read from `next_action` over the log after the writes with --confirm,
and without it over the log with the planned events added in memory (`planned_events`), so the preview and the
confirmed run describe the same state apart from the sentence about what is to be confirmed.

Two more settlements join the plan, `settlements` entries of kind `outcome` and `oneoff`, under the same --confirm.
A worker branch whose last verdict is valid and has no `report-outcome` (the session stopped between the two) gets
the outcome recorded from its report, only when the report's hash still equals the verdict's `reportsha`. A report
that changed since its check cannot be routed on, and the valid verdict it holds would leave the step with no way
forward, so the settlement for it is a second `attempt-verdict` for the same attempt, `failed` with the reason
`report-changed`, recorded under the run lock once: the latest verdict of an attempt is the one that counts, so `next`
then retries the step through the ordinary retry path and the park rules count the attempt like any failed one.
`returned` refuses such a report with `report-changed` and records nothing; resume --confirm is what settles it. A
one-off started and never returned (`open_oneoffs`) is closed by a `worker-finished` event on the oneoff branch with the
worker id `oneoff-abandoned` and the usage `{unreadable: worker-abandoned}`, so the refusal of a second one-off cannot
stick after a session dies. Both are recorded under the run lock on the log read inside it, and skipped when another
session settled them first. Every write made under the run lock refuses `run-closed` on the log it read inside the lock,
and the run root is verified before the lock file is created in it.

Records over the log. When the step to run is named `create` and the records show a slice parent for the
run's spec, the action is `adopt`, naming the parent and saying what disagreed; the engine goes by the
records.

Retry and block. `returned` takes `--attempt N`, the attempt the worker action printed (a worker branch without it
is refused `usage`; the one-off branch takes none). When the branch's newest attempt is not N it is refused
`stale-attempt` before the harness is asked anything and nothing is recorded, so a late `returned` from a session
that outlived a resume cannot fail the retry; a retry that lands after that read is refused by `run_dir.py check
--attempt N` the same way. `returned` first asks the harness whether the worker still runs (`trailhead worker running`);
while it does, `returned` records nothing, spends no attempt and answers verdict `running`, and the session
calls it again once the worker has finished. Otherwise it stores the worker's id with its attempt, reads its
token usage by that id, runs `run_dir.py check`, and records the report's outcome when it is valid. A first
failed attempt is retried at once through `run_dir.py retry`, asking for the stronger model when the failed
attempt was Sonnet. A second failure blocks the run's task (when the run has one) with the reason and tells
the operator, in plain words, what happened, whether any record changed and what to run next.

Usage. Every event the engine writes, or has run_dir.py write for it, carries `opsession`, `optotal` (the
operator session's running total per model) and `opusage` (that total minus the one on the run's previous
event, or the whole total when the session id differs). `worker-finished` carries the worker's whole usage.
An unreadable reading is recorded as `{"unreadable": <reason-code>}`, never as a number.

Safety. A task, step, branch or spec name read from the log, and a record name read from a record, must be
name-shaped or the run stops with `unsafe-record-name` before any command; a worker id must be
`[A-Za-z0-9][A-Za-z0-9_-]{0,63}` (`unsafe-worker-id`) before any read. An operator's answer is stored as
the exact bytes in `<run>/answers/` and an event holds only its relative path and hash. A failed event write
stops the command and prints the writer's reason-code. Every refusal prints `reason`, `reason-code` and
`next` lines on stderr and exits 2.

The harness seam (`Seams`) answers dispatch, usage, records, scripts and the session id, so a test injects
stubs; nothing here names a harness.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import events
import run_dir
import steps
import tier
import worker_guard
from gate_plumbing import safe

PROG = "run_engine.py"
SCRIPTS_DIR = Path(__file__).resolve().parent
ITEM_CAP = 20
STEP_VISIT_CAP = 3
FAILURES_BEFORE_PARK = 2
MAX_FAILED_ATTEMPTS = 4
REPAIRABLE_REASONS = frozenset(
    {
        "report-not-json",
        "report-shape",
        "outcome-unknown",
        "summary-empty",
        "decision-shape",
        "decision-options-few",
        "recommendation-not-an-option",
        "files-shape",
        "file-outside-attempt",
        "file-not-regular",
        "file-malformed",
        "evidence-shape",
    }
)
DEFAULT_MODEL = "sonnet"
STRONGER_MODEL = "opus"
ANSWER_KINDS = (
    "confirm",
    "redirect",
    "stop",
    "choose",
    "free",
    "approve",
    "reply",
    "council",
    "answers",
)
DECISION_BASES = ("operator", "recommendation", "session")
PULL_REQUEST_HANDOFF = "/portage:pull_request create"
WORKER_BRANCH, SCRIPT_BRANCH, ASK_BRANCH, END_BRANCH, ONEOFF_BRANCH = "worker", "script", "ask", "end", "oneoff"
MARKS_FOLDER = "worker-marks"
WORKER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SCRIPT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,60}\.py$")
AGENT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
MAX_INPUT_BYTES = 1 << 20
MAX_STEPS_PER_COMMAND = 500
HARNESS_TIMEOUT_SECONDS = 60
SCRIPT_TIMEOUT_SECONDS = 600
DEFAULT_ONEOFF_ROLE = worker_guard.ONEOFF_ROLE
ONEOFF_ALLOWED_TOOLS = ("Read", "Grep", "Glob")
REPORT_CHANGED = "report-changed"
REPORT_UNREADABLE = (OSError, ValueError, KeyError, TypeError, RecursionError)
ONEOFF_ABANDONED = "worker-abandoned"
ONEOFF_ABANDONED_ID = "oneoff-abandoned"
ALREADY_SETTLED = ("stale-attempt", "attempt-not-open")
SESSION_UNKNOWN = "unknown"
SCRIPT_FAILED = "script-failed"
USAGE_UNAVAILABLE = "usage-unavailable"
QUESTIONS_MAX, OPTIONS_MIN, OPTIONS_MAX = 4, 2, 4
QUESTION_MAX_CHARS, OPTION_MAX_CHARS = 2000, 80
QUESTIONS_FILE = "questions.json"
ADVISOR_BRANCH = steps.ADVISOR_BRANCH
ADVISOR_MODEL = "fable"
#: How the stop advisor runs by the kind of decision its stop is (steps.STOP_KINDS): the model and the reasoning
#: effort it is started on. A routing stop is mechanical, so a cheap run settles it.
ADVISOR_RUNS = {
    "direction": (ADVISOR_MODEL, "high"),
    "judgment": (ADVISOR_MODEL, "high"),
    "routing": ("sonnet", "low"),
}
ADVISOR_CHECK = "advisor_check"
#: The advisor's report outcomes and the one file each leaves in its attempt folder (advisor_check.py).
ADVISOR_OUTCOMES = {"decided": "answer.json", "escalated": "escalation.json", "followup": "followup.json"}
#: How many times the advisor may answer one stop by itself before the operator is asked; an operator's answer
#: anywhere in the run resets it. One below the visit cap, so a stop the advisor keeps sending round is asked
#: before the visit cap parks the run.
ADVISOR_ANSWER_CAP = STEP_VISIT_CAP - 1
ADVISOR_INPUTS = "advisor-inputs.json"
CALL_LOG = "advisor-calls.jsonl"
NEEDS_SAID = {
    "judgment": "a judgment only you can make",
    "context": "context or a fact it could not reach",
    "unknowable": "something nobody can know yet; say how to proceed without it",
}
REPLY_MODE_SAID = {"one-reply": "one reply should settle it", "sidebar": "this needs a sidebar conversation first"}


def answer_kinds(step) -> list[str]:
    """The answer kinds an ask step accepts: its outcome names that are answer kinds, `answers` when it presents
    questions, and always `stop`."""
    return [k for k in ANSWER_KINDS if k == "stop" or (step.get("form") if k == "answers" else k in step["outcomes"])]


class EngineRefusal(Exception):
    def __init__(
        self, code: str, message: str, next_step: str = "fix what the reason names, then run the command again"
    ):
        super().__init__(message)
        self.code = code
        self.next_step = next_step


# -- the pure core ----------------------------------------------------------


def _kind(event: dict) -> str:
    return event["type"].split(".")[-2]


def _reach(stepfile: dict, start: str) -> set[str]:
    seen, stack = {start}, [start]
    while stack:
        for target in stepfile["steps"][stack.pop()]["outcomes"].values():
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def loop_body(stepfile: dict, loop: str) -> set[str]:
    """The steps a loop script's items run through, itself included: reachable from its `item` target and
    leading back to it."""
    inside = {
        name for name in _reach(stepfile, stepfile["steps"][loop]["outcomes"]["item"]) if loop in _reach(stepfile, name)
    }
    return inside | {loop}


def _loops(stepfile: dict) -> list[str]:
    return [n for n, s in stepfile["steps"].items() if s["kind"] == "script" and "item" in s["outcomes"]]


def _exempt_from_visit_cap(stepfile: dict) -> set[str]:
    out: set[str] = set()
    for loop in _loops(stepfile):
        out |= loop_body(stepfile, loop)
    return out


def _park(reason: str, step: str | None, **extra) -> dict:
    return {"action": "park", "phase": None, "reason": reason, "step": step, **extra}


def _adopt(step: dict, records) -> dict | None:
    parent = (records or {}).get("parent")
    if step["name"] != "create" or step["kind"] != "script" or not parent or not (records or {}).get("created_here"):
        return None
    line = f"the log shows step create pending but the records show slice parent {parent} exists; going by the records"
    return {
        "action": "adopt",
        "phase": None,
        "step": "create",
        "parent": parent,
        "disagreement": line,
        "created_here": bool((records or {}).get("created_here")),
    }


def _ran(events_: list[dict]) -> list[dict]:
    """The preparation-step events of scripts that ran to an outcome: a logged failure is not one."""
    return [e for e in events_ if _kind(e) == "preparation-step" and e["data"]["outcome"] != SCRIPT_FAILED]


def _item_for(target: str, history: list[dict], stepfile: dict) -> str | None:
    prep = _ran(history)
    if not prep or prep[-1]["data"]["outcome"] != "item":
        return None
    last = prep[-1]
    loop = stepfile["steps"].get(last["step"])
    if loop is None or loop["kind"] != "script" or "item" not in loop["outcomes"]:
        return None
    return last["data"].get("item") if target in loop_body(stepfile, last["step"]) - {last["step"]} else None


def _operator_answered(event: dict) -> bool:
    """An answer the operator gave: by kind, or in their own words the advisor wrote up. The advisor's own answers
    are not, so they reset neither the visit cap nor the advisor's own cap."""
    return _kind(event) == "operator-answer" and event["data"].get("answeredby") != "advisor"


def _advisor_answers(history: list[dict], step: str) -> int:
    """How many times the advisor answered the step by itself since the operator last answered anywhere."""
    count = 0
    for e in history:
        if _operator_answered(e):
            count = 0
        elif _kind(e) == "operator-answer" and e["step"] == step:
            count += 1
    return count


def _route(target: str, history: list[dict], stepfile: dict, records) -> dict:
    step = stepfile["steps"][target]
    adopt = _adopt(step, records)
    if adopt:
        return adopt
    since_answer = history[max((i for i, e in enumerate(history) if _operator_answered(e)), default=-1) + 1 :]
    visits = sum(1 for e in since_answer if _kind(e) == "step-entered" and e["step"] == target)
    if visits >= STEP_VISIT_CAP and target not in _exempt_from_visit_cap(stepfile):
        return _park("step-visit-cap", target)
    kind = step["kind"]
    if kind == "worker":
        if step["branches"]:
            entries = [
                _entry(b["name"], b["agent"], "begin", 1, retry_model(history, target, b["name"]), False)
                for b in step["branches"]
            ]
            action = _workers_action(step, phase="begin", seq=None, entries=entries)
        else:
            model = retry_model(history, target)
            action = _worker_action(step, phase="begin", seq=None, attempt=1, model=model, retry=False)
        item = _item_for(target, history, stepfile)
        if item is not None:
            action["item"] = item
        return action
    if kind == "script":
        return {
            "action": "script-run",
            "phase": "begin",
            "step": target,
            "script": step["script"],
            "loop": "item" in step["outcomes"],
        }
    if kind == "ask":
        return {"action": "ask", "phase": "begin", "step": target, "outcomes": list(step["outcomes"])}
    return {"action": "end", "phase": "begin", "step": target}


def _worker_action(step: dict, *, phase: str, seq, attempt: int, model: str, retry: bool) -> dict:
    return {
        "action": "worker",
        "phase": phase,
        "step": step["name"],
        "seq": seq,
        "branch": WORKER_BRANCH,
        "attempt": attempt,
        "agent": step["agent"],
        "model": model,
        "retry": retry,
        "outcomes": list(step["outcomes"]),
        "success": list(step["success"]),
        "requires": {k: list(v) for k, v in step["requires"].items()},
    }


def _branch_specs(step: dict) -> list[dict]:
    """The worker branches a worker step starts: the branches it declares, else the one `worker` branch."""
    if step["branches"]:
        return [dict(b) for b in step["branches"]]
    return [{"name": WORKER_BRANCH, "agent": step["agent"], "procedure": step["procedure"], "tools": step["tools"]}]


def _entry(branch: str, agent: str, phase: str, attempt: int, model: str, retry: bool) -> dict:
    return {"branch": branch, "agent": agent, "phase": phase, "attempt": attempt, "model": model, "retry": retry}


def _workers_action(step: dict, *, phase: str, seq, entries: list[dict]) -> dict:
    return {
        "action": "workers",
        "phase": phase,
        "step": step["name"],
        "seq": seq,
        "branches": entries,
        "outcomes": list(step["outcomes"]),
        "success": list(step["success"]),
        "requires": {k: list(v) for k, v in step["requires"].items()},
    }


def group_outcome(step: dict, reported: list[str]) -> str | None:
    """The outcome of a group step whose branches reported `reported`: the first outcome in the step's declared
    order that some branch reported and that is not a success outcome, else the first success outcome in declared
    order that some branch reported."""
    named = set(reported)
    declared = list(step["outcomes"])
    for wanted in ([o for o in declared if o not in step["success"]], [o for o in declared if o in step["success"]]):
        found = next((o for o in wanted if o in named), None)
        if found is not None:
            return found
    return None


def retry_model(history: list[dict], step: str, branch: str = WORKER_BRANCH) -> str:
    """The stronger model once an attempt of `branch` at `step`, in any visit of it in this run, ran on Sonnet and
    failed (an interrupted attempt is not a failure), else the default."""
    failed = {
        (e["seq"], e["attempt"])
        for e in history
        if _kind(e) == "attempt-verdict"
        and e["branch"] == branch
        and e["step"] == step
        and e["data"]["verdict"] == "failed"
    }
    ran = any(
        _kind(e) == "worker-started"
        and e["branch"] == branch
        and e["step"] == step
        and e["data"].get("model") == DEFAULT_MODEL
        and (e["seq"], e["attempt"]) in failed
        for e in history
    )
    return STRONGER_MODEL if ran else DEFAULT_MODEL


def _of_branch(here: list[dict], kind: str, branch: str) -> dict[int, dict]:
    return {e["attempt"]: e for e in here if _kind(e) == kind and e["branch"] == branch}


def next_action(history: list[dict], stepfile: dict, records=None) -> dict:
    """The next action for the run whose events are `history`, the same way for every step file."""
    if not any(_kind(e) == "run-opened" for e in history):
        raise ValueError("the history holds no run-opened event")
    if any(_kind(e) == "run-closed" for e in history):
        last = [e for e in history if _kind(e) == "step-entered"]
        return {"action": "end", "phase": "closed", "step": last[-1]["step"] if last else None, "closed": True}
    entered = [e for e in history if _kind(e) == "step-entered"]
    if not entered:
        return _route(stepfile["start"], history, stepfile, records)
    cur = max(entered, key=lambda e: e["seq"])
    step = stepfile["steps"].get(cur["step"])
    if step is None:
        return _park("unknown-step", cur["step"])
    here = [e for e in history if e["seq"] == cur["seq"]]
    kind = step["kind"]
    if kind == "worker":
        return _after_worker(step, cur["seq"], here, history, stepfile, records)
    if kind == "script":
        return _after_script(step, cur["seq"], here, history, stepfile, records)
    if kind == "ask":
        return _after_ask(step, cur["seq"], here, history, stepfile, records)
    return {"action": "end", "phase": "entered", "step": step["name"], "seq": cur["seq"]}


def _retired(spec: dict, here: list[dict], branch: str, step_name: str) -> dict | None:
    """A park when the branch's open attempt was started as an agent other than the one the step file names for
    it now (the agent was removed or renamed after the run began)."""
    started = _of_branch(here, "attempt-started", branch)
    if not started:
        return None
    last = max(started)
    if last in _of_branch(here, "attempt-verdict", branch):
        return None
    began = _of_branch(here, "worker-started", branch).get(last)
    if began is None or began["data"]["role"] == spec["agent"]:
        return None
    return _park("agent-retired", step_name, branch=branch, role=began["data"]["role"])


def _repairable(verdict_data: dict) -> bool:
    """A failed attempt the worker can mend by rewriting what it put: its report broke the report's format, or a
    step file check refused a required file (the verdict then carries the check's `detail`)."""
    return verdict_data["reason"] in REPAIRABLE_REASONS or bool(verdict_data.get("detail"))


def _parks_after(verdict_datas) -> bool:
    """Whether the failed attempts of one branch end its retries: FAILURES_BEFORE_PARK of them were not
    repairable, or MAX_FAILED_ATTEMPTS of them failed whatever the cause. An interrupted attempt is not a failure."""
    failed = [d for d in verdict_datas if d["verdict"] == "failed"]
    return (
        sum(1 for d in failed if not _repairable(d)) >= FAILURES_BEFORE_PARK or len(failed) >= MAX_FAILED_ATTEMPTS
    )


def _after_group(step, seq, here, history, stepfile, records) -> dict:
    """Where a group step stands: parked when a branch's failures end its retries (_parks_after), a retry for each
    branch whose attempt failed
    short of that, the branches still open, and, once every branch has a valid report, the route of the group
    outcome."""
    pending, retries, reported = [], [], []
    for spec in step["branches"]:
        name = spec["name"]
        retired = _retired(spec, here, name, step["name"])
        if retired:
            return retired
        started = _of_branch(here, "attempt-started", name)
        if not started:
            continue
        verdicts = _of_branch(here, "attempt-verdict", name)
        dispatched = _of_branch(here, "worker-started", name)
        last = max(started)
        if last not in verdicts:
            phase = "resume" if last in dispatched else "dispatch"
            model = dispatched[last]["data"].get("model") if last in dispatched else None
            if model is None:
                model = retry_model(history, step["name"], name) if last > 1 else DEFAULT_MODEL
            pending.append(_entry(name, spec["agent"], phase, last, model, last > 1))
        elif verdicts[last]["data"]["verdict"] == "valid":
            outcome = _of_branch(here, "report-outcome", name).get(last)
            reported.append(outcome["data"]["outcome"] if outcome else None)
        elif _parks_after(v["data"] for v in verdicts.values()):
            return _park(
                "second-failure",
                step["name"],
                branch=name,
                reason_code=verdicts[last]["data"]["reason"],
                attempts=last,
            )
        else:
            model = retry_model(history, step["name"], name)
            retries.append(_entry(name, spec["agent"], "retry", last + 1, model, True))
    if not any(_of_branch(here, "attempt-started", b["name"]) for b in step["branches"]):
        entries = [
            _entry(b["name"], b["agent"], "begin", 1, retry_model(history, step["name"], b["name"]), False)
            for b in step["branches"]
        ]
        return _workers_action(step, phase="begin", seq=seq, entries=entries)
    if retries:
        return _workers_action(step, phase="retry", seq=seq, entries=retries)
    if pending:
        phase = "dispatch" if any(e["phase"] == "dispatch" for e in pending) else "resume"
        return _workers_action(step, phase=phase, seq=seq, entries=pending)
    outcome = None if None in reported else group_outcome(step, reported)
    target = step["outcomes"].get(outcome) if outcome else None
    if target is None:
        return _park("no-route", step["name"])
    return _route(target, history, stepfile, records)


def _after_worker(step, seq, here, history, stepfile, records) -> dict:
    if step["branches"]:
        return _after_group(step, seq, here, history, stepfile, records)
    retired = _retired(step, here, WORKER_BRANCH, step["name"])
    if retired:
        return retired
    started = _of_branch(here, "attempt-started", WORKER_BRANCH)
    verdicts = _of_branch(here, "attempt-verdict", WORKER_BRANCH)
    dispatched = _of_branch(here, "worker-started", WORKER_BRANCH)
    outcomes = _of_branch(here, "report-outcome", WORKER_BRANCH)
    if not started:
        return _worker_action(
            step, phase="begin", seq=seq, attempt=1, model=retry_model(history, step["name"]), retry=False
        )
    last = max(started)
    if last not in verdicts:
        phase = "resume" if last in dispatched else "dispatch"
        model = dispatched[last]["data"].get("model") if last in dispatched else None
        if model is None:
            model = retry_model(history, step["name"]) if last > 1 else DEFAULT_MODEL
        return _worker_action(step, phase=phase, seq=seq, attempt=last, model=model, retry=last > 1)
    verdict = verdicts[last]["data"]["verdict"]
    if verdict == "valid":
        reported = outcomes.get(last)
        target = step["outcomes"].get(reported["data"]["outcome"]) if reported else None
        if target is None:
            return _park("no-route", step["name"])
        return _route(target, history, stepfile, records)
    if _parks_after(v["data"] for v in verdicts.values()):
        if step["on_failure"]:
            return _route(step["on_failure"], history, stepfile, records)
        return _park("second-failure", step["name"], reason_code=verdicts[last]["data"]["reason"], attempts=last)
    model = retry_model(history, step["name"])
    return _worker_action(step, phase="retry", seq=seq, attempt=last + 1, model=model, retry=True)


def _item_count(history: list[dict], loop: str) -> int:
    count = 0
    for e in _ran(history):
        if e["step"] == loop:
            count = count + 1 if e["data"]["outcome"] == "item" else 0
    return count


def _after_script(step, seq, here, history, stepfile, records) -> dict:
    prepared = _ran(here)
    if not prepared:
        return {
            "action": "script-run",
            "phase": "run",
            "step": step["name"],
            "seq": seq,
            "script": step["script"],
            "loop": "item" in step["outcomes"],
        }
    outcome = prepared[-1]["data"]["outcome"]
    limit = step.get("item_limit") or ITEM_CAP
    if outcome == "item" and _item_count(history, step["name"]) > limit:
        return _park("loop-cap", step["name"], limit=limit)
    target = step["outcomes"].get(outcome)
    if target is None:
        return _park("no-route", step["name"])
    return _route(target, history, stepfile, records)


def _after_ask(step, seq, here, history, stepfile, records) -> dict:
    answered = [e for e in here if _kind(e) == "operator-answer"]
    if answered:
        outcome = answered[-1]["data"].get("outcome")
        if outcome is None:
            return _park("operator-stopped", step["name"])
        target = step["outcomes"].get(outcome)
        if target is None:
            return _park("no-route", step["name"])
        return _route(target, history, stepfile, records)
    asked = any(_kind(e) == "ask" for e in here)
    base = {
        "action": "ask",
        "phase": "waiting" if asked else "present",
        "step": step["name"],
        "seq": seq,
        "outcomes": list(step["outcomes"]),
    }
    if step.get("advisor") is None or not asked:
        return base
    return _after_advised_ask(step, seq, here, history, base)


def advisor_run(step: dict) -> tuple[str, str, str]:
    """The stop's kind and the model and effort its advisor runs on; an advisor with no kind is a judgment stop's."""
    kind = step["advisor"].get("kind") or steps.DEFAULT_STOP_KIND
    model, effort = ADVISOR_RUNS.get(kind, ADVISOR_RUNS[steps.DEFAULT_STOP_KIND])
    return kind, model, effort


def advisor_says(step: dict) -> str:
    """The one line the session says while the stop's advisor works: the step file's `says`, else a plain default."""
    return step["advisor"].get("says") or f"The advisor is weighing the {step['name']} stop before it reaches you."


def _advisor_action(step: dict, *, phase: str, seq, attempt: int, mode: str) -> dict:
    _, model, effort = advisor_run(step)
    return {
        "action": "worker",
        "phase": phase,
        "step": step["name"],
        "seq": seq,
        "branch": ADVISOR_BRANCH,
        "attempt": attempt,
        "agent": step["advisor"]["agent"],
        "model": model,
        "effort": effort,
        "says": advisor_says(step),
        "retry": attempt > 1,
        "mode": mode,
        "outcomes": list(ADVISOR_OUTCOMES),
        "success": list(ADVISOR_OUTCOMES),
        "requires": {},
    }


def _after_advised_ask(step, seq, here, history, base) -> dict:
    """Where a shown stop with an advisor stands. The advisor goes first: it decides the stop (the engine records
    its answer), escalates one question to the operator, or, once the operator has answered in their own words,
    writes the answer those words give or asks a plain follow-up. Words given after the advisor's last valid
    attempt start a new attempt. A stop the advisor has answered ADVISOR_ANSWER_CAP times since the operator last
    answered goes to the operator before the advisor runs; an advisor whose retries are over hands the stop to the
    operator to answer by kind. A stop entered with no advisor branch (a run that reached it before its step file
    named an advisor) waits on the operator as any ask does."""
    started = _of_branch(here, "attempt-started", ADVISOR_BRANCH)
    if not started:
        return base
    verdicts = _of_branch(here, "attempt-verdict", ADVISOR_BRANCH)
    dispatched = _of_branch(here, "worker-started", ADVISOR_BRANCH)
    outcomes = _of_branch(here, "report-outcome", ADVISOR_BRANCH)
    words = [e for e in here if _kind(e) == "operator-words"]
    mode = "translate" if words else "decide"
    last = max(started)

    def waiting(why: str, answer_with: str) -> dict:
        return {**base, "phase": "advised", "advisor": why, "answer_with": answer_with, "attempt": last}

    if last not in verdicts:
        capped = mode == "decide" and _advisor_answers(history, step["name"]) >= ADVISOR_ANSWER_CAP
        if last not in dispatched and capped:
            return waiting("capped", "words")
        phase = "resume" if last in dispatched else "dispatch"
        return _advisor_action(step, phase=phase, seq=seq, attempt=last, mode=mode)
    data = verdicts[last]["data"]
    if data["verdict"] == "valid":
        if any(w["attempt"] > last for w in words):
            return _advisor_action(step, phase="again", seq=seq, attempt=last + 1, mode=mode)
        reported = outcomes.get(last)
        outcome = reported["data"]["outcome"] if reported else None
        if outcome == "decided":
            return {"action": "advised", "phase": "record", "step": step["name"], "seq": seq, "attempt": last}
        if outcome in ("escalated", "followup"):
            return waiting(outcome, "words")
        return _park("no-route", step["name"])
    if _parks_after(v["data"] for v in verdicts.values()):
        return waiting("failed", "kinds")
    return _advisor_action(step, phase="retry", seq=seq, attempt=last + 1, mode=mode)


# -- the harness seam -------------------------------------------------------


def _trailhead(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["trailhead", *argv], capture_output=True, text=True, timeout=HARNESS_TIMEOUT_SECONDS)


def _name_or(value, fallback: str) -> str:
    return value if isinstance(value, str) and events.NAME_RE.fullmatch(value) else fallback


def real_dispatch(role: str, kind: str, model: str | None, effort: str | None = None):
    """The dispatch object `trailhead worker dispatch` returns, or None when the harness offers none. `effort` is
    passed on only when given, so the harness's own default holds otherwise."""
    argv = ["worker", "dispatch", "--role", role, "--kind", kind, "--json"]
    if model:
        argv += ["--model", model]
    if effort:
        argv += ["--effort", effort]
    try:
        done = _trailhead(argv)
        doc = json.loads(done.stdout)
    except (OSError, subprocess.TimeoutExpired):
        raise EngineRefusal("dispatch-unavailable", "trailhead worker dispatch could not be run") from None
    except ValueError:
        raise EngineRefusal("dispatch-unreadable", "trailhead worker dispatch printed no JSON") from None
    if done.returncode != 0 or not isinstance(doc, dict) or "error" in doc:
        code = _name_or(doc.get("error") if isinstance(doc, dict) else None, "dispatch-refused-by-seam")
        raise EngineRefusal(code, f"trailhead worker dispatch refused: {code}")
    return doc.get("dispatch")


def real_usage(worker_id: str | None) -> dict:
    """A worker's token usage by its id, or the operator session's when `worker_id` is None; never raises."""
    argv = ["worker", "usage", *(["--worker", worker_id] if worker_id else ["--session"]), "--json"]
    try:
        doc = json.loads(_trailhead(argv).stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {"unreadable": True, "reason": USAGE_UNAVAILABLE}
    if not isinstance(doc, dict):
        return {"unreadable": True, "reason": USAGE_UNAVAILABLE}
    if "error" in doc:
        return {"unreadable": True, "reason": _name_or(doc["error"], USAGE_UNAVAILABLE)}
    return doc


def real_running(worker_id: str):
    """Whether the worker is still running, per `trailhead worker running`: True, False, or None when the harness
    cannot tell or the call fails; never raises."""
    try:
        doc = json.loads(_trailhead(["worker", "running", "--worker", worker_id, "--json"]).stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    running = doc.get("running") if isinstance(doc, dict) else None
    return running if isinstance(running, bool) else None


def real_script(path: Path, args: list[str]):
    return subprocess.run(
        [sys.executable, str(path), *args], capture_output=True, text=True, timeout=SCRIPT_TIMEOUT_SECONDS
    )


def read_records(spec: str, runner=None, run_id: str | None = None) -> dict:
    """What the records say about a run's spec: `{"parent": <name of its open slice parent task> or None,
    "created_here": <whether that parent carries the label craft/slice-run=<run_id>>}`. A parent this run
    created is preferred over another one."""
    runner = runner or events.lore_runner
    if not events.NAME_RE.fullmatch(spec):
        raise EngineRefusal("unsafe-record-name", "the spec name is not a safe name")
    query = (
        f"kind:task related-spec:{spec} has:label.craft.slice-parent "
        "-status:done -status:dropped -status:superseded"
    )
    try:
        done = runner(["search", query, "--json", "--limit", "20"])
        hits = json.loads(done.stdout).get("hits") if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        hits = None
    if not isinstance(hits, list):
        raise EngineRefusal("records-unreadable", "lore could not say whether the spec has a slice parent")
    names = []
    for hit in hits:
        hit_id = hit.get("id") if isinstance(hit, dict) else None
        segs = hit_id.split("/") if isinstance(hit_id, str) else []
        if len(segs) >= 3 and "task" in segs[1:-1]:
            names.append("/".join(segs[segs.index("task", 1) + 1 :]))
    for name in names:
        if not events.NAME_RE.fullmatch(name):
            raise EngineRefusal("unsafe-record-name", "a record the spec links to has a name that is not a safe name")
    names.sort()
    mine = [n for n in names if run_id is not None and _slice_run(n, runner) == run_id]
    chosen = (mine or names or [None])[0]
    return {"parent": chosen, "created_here": bool(mine)}


def _slice_run(name: str, runner) -> str | None:
    try:
        done = runner(["record", "show", f"task/{name}", "--json"])
        labels = json.loads(done.stdout)["sidecar"]["labels"] if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        labels = None
    if not isinstance(labels, dict):
        raise EngineRefusal("records-unreadable", "lore could not read a slice parent's labels")
    return labels.get("craft/slice-run")


class Seams:
    """What the engine asks of the outside world; every field is a callable a test can replace."""

    def __init__(self, dispatch=None, usage=None, records=None, script=None, running=None):
        self.dispatch = dispatch or real_dispatch
        self.usage = usage or real_usage
        self.running = running or real_running
        self.records = records or read_records
        self.script = script or real_script


def normalize_usage(raw) -> dict:
    """The event form of a `trailhead worker usage` answer: per-model counts, or `{"unreadable": code}`."""
    if not isinstance(raw, dict) or raw.get("unreadable") is not False or not isinstance(raw.get("models"), dict):
        reason = raw.get("reason") if isinstance(raw, dict) else None
        return {"unreadable": _name_or(reason, USAGE_UNAVAILABLE)}
    names = {
        "in": "input_tokens",
        "out": "output_tokens",
        "cache_write": "cache_creation_input_tokens",
        "cache_read": "cache_read_input_tokens",
    }
    out: dict = {}
    for model, counts in raw["models"].items():
        key = re.sub(r"[^A-Za-z0-9._-]", "-", str(model))[:100].lstrip("-._") or "model"
        mine = out.setdefault(key, {k: 0 for k in names})
        for short, long in names.items():
            n = counts.get(long, 0) if isinstance(counts, dict) else 0
            mine[short] += n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else 0
    return out


def usage_since(total: dict, session: str, previous: dict | None) -> dict:
    """What the session used since the previous event: the whole total when there is no comparable earlier
    reading (none, another session, or an unreadable one), else the per-model difference."""
    if "unreadable" in total or previous is None:
        return total
    if previous["session"] != session or "unreadable" in previous["total"]:
        return total
    return {
        model: {k: max(0, n - previous["total"].get(model, {}).get(k, 0)) for k, n in counts.items()}
        for model, counts in total.items()
    }


# -- messages ---------------------------------------------------------------

PARK_MESSAGES = {
    "dispatch-refused": (
        "This harness offers no way to start the {role} worker, so the run is parked at step {step}. "
        "No record changed. Run `trailhead worker dispatch --role {role} --kind ordinary --json` to see why, "
        "then run next again."
    ),
    "second-failure": (
        "The worker at step {step} failed its check {attempts} times ({reason_code} the last time), "
        "so the run is parked. No record changed "
        "here (a blocked task, if the run has one, was set when the second report was checked). Read the "
        "reports under the run directory, then decide whether to restart the step."
    ),
    "agent-retired": (
        "The {role} agent that step {step} started no longer exists in the step file, so the run is parked. No "
        "record changed. Restart the run: a worker of a removed agent is denied by the worker guard, and the run "
        "cannot go on without it."
    ),
    "loop-cap": (
        "The loop at step {step} returned more than {limit} items, so the run is parked. "
        "No record changed. Look at the script's output for why it never says none, then run next again."
    ),
    "step-visit-cap": (
        "Step {step} has been reached " + str(STEP_VISIT_CAP) + " times since the last answer, so the run is parked "
        "rather than go round again. No record changed. Tell the operator; no command continues a parked run, so "
        "to go on they start a new run."
    ),
    "script-failed": (
        "The script for step {step} failed or printed no outcome, so the run is parked. No record changed. "
        "Fix the script's problem, then run next again to run it again."
    ),
    "script-failed-questions": (
        "The render script for step {step} printed a questions document that breaks the rule {code}, so the "
        "run is parked and nothing was asked. No record changed. Fix the script, then run next again to render "
        "it again."
    ),
    "ask-file-unwritable": (
        "An ask file in the step directory {step_dir} for step {step} could not be written ({code}): a planted "
        "symlink, a FIFO, a file that is not a regular file, or a write error. The run is parked and nothing was "
        "asked. No record changed. Once you clear it, run next again."
    ),
    "operator-stopped": (
        "The operator answered stop and step {step} has no stop outcome, so the run is parked. No record "
        "changed. Close the run with run_dir.py close when you are sure."
    ),
    "no-route": (
        "The outcome recorded at step {step} leads nowhere in the step file, so the run is parked. No "
        "record changed. Check the step file against the report, then run next again."
    ),
    "unknown-step": (
        "The log's current step {step} is not in the step file, so the run is parked. No record changed. "
        "Pass the step file the run started with."
    ),
}


def describe(action: dict, denial: str | None = None) -> str:
    key = action.get("reason")
    if action.get("code") == "ask-file-unwritable":
        key = "ask-file-unwritable"
    elif action.get("code"):
        key = "script-failed-questions"
    message = PARK_MESSAGES.get(key, "The run is parked. No record changed.").format(
        code=action.get("code"),
        role=action.get("role"),
        step=action.get("step"),
        step_dir=action.get("step_dir"),
        reason_code=action.get("reason_code"),
        attempts=action.get("attempts"),
        limit=action.get("limit"),
    )
    if action.get("reason") == "second-failure" and action.get("branch"):
        message += f" It was branch {action['branch']} that failed."
    if action.get("reason") == "agent-retired":
        message += f" It was branch {action['branch']} that started it."
    if action.get("reason") in ("second-failure", "agent-retired"):
        message += _denial_sentence(denial)
    return message


def _denial_sentence(denial: str | None) -> str:
    """The sentence naming the worker guard's latest blocking denial (`worker_guard.latest_denial`), or nothing."""
    return f" The worker guard's latest denial in this run: {denial}." if denial else ""


# -- the commands -----------------------------------------------------------


class Called:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    def line(self, key: str, default: str | None = None) -> str | None:
        for ln in self.err.splitlines():
            if ln.startswith(f"{run_dir.PROG}: {key}: "):
                return ln.split(": ", 2)[2]
        return default

    def fields(self) -> dict:
        return dict(ln.split(": ", 1) for ln in self.out.splitlines() if ": " in ln)


class Engine:
    def __init__(self, a, *, seams, harness_reader, agents_dir, scripts_dir, git, now, env, runner, hostname, token):
        self.a = a
        self.seams = seams
        self.harness_reader = harness_reader
        self.agents_dir = Path(agents_dir)
        self.scripts_dir = Path(scripts_dir)
        self.runner = runner
        now = now or (lambda: datetime.now(timezone.utc))
        token = token or (lambda: secrets.token_hex(3))
        self.rd_kw = {
            "git": git,
            "now": now,
            "env": env,
            "runner": runner,
            "hostname": hostname,
            "token": token,
            "annotate": self.annotate,
        }
        self.ctx = run_dir.Ctx(
            SimpleNamespace(vault=a.vault), git, env, now, runner, hostname, token, annotate=self.annotate
        )
        self._stepfile = None
        self.runid = None
        self._session = None
        self._records = None
        self.planned_details: dict[tuple[str, int], str] = {}
        self.root = None
        self.placement = None
        self.opened = None

    # -- run_dir -----------------------------------------------------------

    def rd(self, cmd: str, *args: str) -> dict:
        argv = [cmd, "--repo", self.a.repo]
        if self.a.vault:
            argv += ["--vault", self.a.vault]
        argv += ["--run", self.runid, *args]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_dir.main(argv, **self.rd_kw)
        called = Called(code, out.getvalue(), err.getvalue())
        if code != 0:
            raise EngineRefusal(
                called.line("reason-code", "run-dir-refused"),
                called.line("reason", "run_dir.py refused"),
                called.line("next", "see run_dir.py's reason"),
            )
        return called.fields()

    def read(self):
        pl, root, state, gaps = run_dir.read_run(self.ctx, self.a.repo, self.a.run)
        for rel, line, code in gaps:
            key = _unsafe_name_key(self.ctx.vault, rel, line)
            if key:
                raise EngineRefusal(
                    "unsafe-record-name",
                    f"the event log holds a {key} that is not a safe name: {events.printable(rel)}:{line}",
                    "stop and report the file and line to the operator; do not edit the log",
                )
            raise EngineRefusal(
                "log-gap",
                f"the event log has a line this run cannot account for: {events.printable(rel)}:{line} ({code})",
                "stop and report the file and line to the operator; do not edit the log",
            )
        run_dir._assert_holder(self.ctx, pl, state.opened)
        self.runid = state.opened["runid"]
        self.root = root
        self.placement = pl
        self.opened = state.opened
        return state

    def run_locked(self):
        """The run lock, taken only once the run root has been verified: `_ensure_root` refuses a root that is a
        symlink or not ours, and the lock file is created inside the root, so the check comes first. Needs `read` to
        have run."""
        root = run_dir._ensure_root(self.ctx, self.placement, self.opened)
        return run_dir._locked(root, self.ctx.host, self.ctx.now)

    def emit(self, kind, data, state, *, branch, attempt, step=None, seq=None):
        with self.run_locked():
            return self.emit_locked(kind, data, state, branch=branch, attempt=attempt, step=step, seq=seq)

    def emit_locked(self, kind, data, state, *, branch, attempt, step=None, seq=None):
        """`emit` for a caller that already holds the run lock (the lock is not re-entrant)."""
        run_dir._ensure_root(self.ctx, self.placement, state.opened)
        return self.ctx.emit(
            kind,
            data,
            state.opened,
            step=step or state.step or "run",
            seq=state.seq if seq is None else seq,
            branch=branch,
            attempt=attempt,
            task=state.task,
        )

    def refuse_closed(self, state) -> None:
        """Refuse `run-closed` when `state` shows the run closed: every command that writes under the run lock asks
        it of the log it reads inside the lock, so a close that landed while the lock was awaited stops the write."""
        if state.closed:
            raise EngineRefusal("run-closed", "the run is closed", "open a new run")

    # -- usage -------------------------------------------------------------

    def annotate(self, kind: str) -> dict:
        if self._session is None:
            raw = self.seams.usage(None)
            session = raw.get("session_id") if isinstance(raw, dict) else None
            self._session = (_name_or(session, SESSION_UNKNOWN), normalize_usage(raw))
        session, total = self._session
        previous = None
        try:
            prior, _ = events.read_events(
                self.ctx.vault, run=self.runid, since_month=events.read_floor_month(self.runid)
            )
        except OSError:
            prior = []
        if prior and "optotal" in prior[-1]["data"]:
            previous = {"session": prior[-1]["data"].get("opsession"), "total": prior[-1]["data"]["optotal"]}
        return {"opsession": session, "optotal": total, "opusage": usage_since(total, session, previous)}

    # -- step file and records ---------------------------------------------

    def stepfile(self, harness_names: list[str] | None = None) -> dict:
        """The loaded step file; `harness_names` stands in for the harness registry's, for a caller (resume) that
        must not depend on the registry being readable."""
        if self._stepfile is None:
            self._stepfile = self._load_stepfile(harness_names)
        return self._stepfile

    def _load_stepfile(self, harness_names: list[str] | None = None) -> dict:
        if not self.a.steps:
            raise EngineRefusal("usage", "--steps is required", "pass --steps naming the ritual's step file")
        try:
            names = self.harness_reader() if harness_names is None else harness_names
            sf = steps.load_steps(self.a.steps, agents_dir=self.agents_dir, harness_names=names)
        except steps.StepFileError as e:
            raise EngineRefusal(e.code, e.message, "repair the step file") from None
        except steps.HarnessNamesUnavailable as e:
            raise EngineRefusal("harness-names-unreadable", str(e), "run trailhead worker harnesses --json") from None
        for step in sf["steps"].values():
            if step["kind"] == "ask":
                step["advisor"] = steps.advisor_of(step)
            if not run_dir.STEP_RE.fullmatch(step["name"]):
                raise EngineRefusal(
                    "unsafe-value",
                    f"step name {step['name'][:40]!r} is not a safe step name ({run_dir.STEP_RE.pattern})",
                )
            for outcome in step["outcomes"]:
                if not run_dir.OUTCOME_RE.fullmatch(outcome):
                    raise EngineRefusal("unsafe-value", f"outcome {outcome[:40]!r} is not a safe outcome name")
            for field in ("script", "render"):
                if step[field] is not None and not SCRIPT_RE.fullmatch(step[field]):
                    raise EngineRefusal(
                        "unsafe-value", f"{field} {step[field][:40]!r} is not a plain script file name"
                    )
        return sf

    def records(self, sf: dict, state) -> dict | None:
        if "create" not in sf["steps"]:
            return None
        if self._records is None:
            found = self.seams.records(state.opened["spec"], state.opened["runid"])
            parent = found.get("parent")
            if parent is not None and not (isinstance(parent, str) and events.NAME_RE.fullmatch(parent)):
                raise EngineRefusal(
                    "unsafe-record-name", "a record the run's spec links to has a name that is not a safe name"
                )
            self._records = found
        return self._records

    # -- paths -------------------------------------------------------------

    def attempt_dir(self, state, branch: str, attempt: int) -> Path:
        return self.root.joinpath(*run_dir._attempt_parts(state, branch, attempt))

    def say(self, out: dict) -> int:
        print(json.dumps(out))
        return 0

    # -- next --------------------------------------------------------------

    def cmd_next(self) -> int:
        for _ in range(MAX_STEPS_PER_COMMAND):
            state = self.read()
            sf = self.stepfile()
            action = next_action(state.events, sf, self.records(sf, state))
            out = self.perform(action, sf, state)
            if out is not None:
                return self.say({"run": self.runid, **out})
        raise EngineRefusal("loop-runaway", "the engine ran too many steps in one command")

    def task(self, state) -> str | None:
        return getattr(self.a, "task", None) or state.task

    def begin(self, step: dict, branches: str, state) -> None:
        """Enter `step` with `branches` (comma-separated branch names)."""
        self.settle(state)
        args = ["--step", step["name"], "--branches", branches, "--outcomes", ",".join(step["outcomes"])]
        if step["success"]:
            args += ["--success", ",".join(step["success"])]
        for outcome, claims in step["requires"].items():
            args += ["--require", f"{outcome}={'+'.join(claims)}"]
        for outcome, names in step["files"].items():
            args += ["--require-file", f"{outcome}={'+'.join(names)}"]
        for fname, keys in step["file_keys"].items():
            args += ["--require-key", f"{fname}={'+'.join(keys)}"]
        for fname, module in step["file_checks"].items():
            args += ["--check-file", f"{fname}={module}"]
        task = self.task(state)
        if task:
            args += ["--task", task]
        self.rd("begin", *args)

    def begin_advised(self, step: dict, state) -> None:
        """Enter an ask step that has an advisor: its ask branch and the advisor's, whose report names one of
        ADVISOR_OUTCOMES and leaves that outcome's file, checked by advisor_check."""
        self.settle(state)
        names = ",".join(ADVISOR_OUTCOMES)
        args = ["--step", step["name"], "--branches", f"{ASK_BRANCH},{ADVISOR_BRANCH}", "--outcomes", names]
        args += ["--success", names]
        for outcome, fname in ADVISOR_OUTCOMES.items():
            args += ["--require-file", f"{outcome}={fname}", "--check-file", f"{fname}={ADVISOR_CHECK}"]
        task = self.task(state)
        if task:
            args += ["--task", task]
        self.rd("begin", *args)

    def settle(self, state) -> None:
        """Close an attempt of a step the engine itself ran, left open when an earlier command stopped."""
        for name, b in state.branches.items():
            if b.open and name != WORKER_BRANCH:
                self.emit(
                    "attempt-verdict", {"verdict": "valid", "reason": "settled"}, state, branch=name, attempt=b.last
                )

    def perform(self, action: dict, sf: dict, state) -> dict | None:
        kind, phase = action["action"], action["phase"]
        if kind == "adopt" and action["created_here"]:
            self.begin(sf["steps"][action["step"]], SCRIPT_BRANCH, state)
            return {**action, "message": _adopt_message(action)}
        if kind in ("park", "adopt"):
            if kind == "park":
                parked = sf["steps"].get(action["step"])
                specs = _branch_specs(parked) if parked and parked["kind"] == "worker" else []
                named = [b for b in specs if b["name"] == action.get("branch", WORKER_BRANCH)]
                role = (named or specs or [{"agent": None}])[0]["agent"]
                if action.get("reason") == "agent-retired":
                    role = action["role"]
                message = describe(action, worker_guard.latest_denial(self.root, role) if role else None)
            else:
                message = _adopt_message(action)
            return {**action, "message": message}
        if kind == "end":
            if phase == "begin":
                self.begin(sf["steps"][action["step"]], END_BRANCH, state)
                state = self.read()
                self.emit(
                    "attempt-verdict", {"verdict": "valid", "reason": "step-ended"}, state, branch=END_BRANCH, attempt=1
                )
                return None
            made, why, report = self.last_result(state), self.ended_by(state), self.last_report(state)
            handoff = self.last_handoff(state, made[0])
            calls = self.write_call_log(state)
            if phase == "entered":
                self.rd("close")
            return {
                **({"calls": [_say_call(c) for c in calls]} if calls else {}),
                "action": "end",
                "step": action["step"],
                "closed": True,
                "parent": made[0],
                "closed_stuck": made[1],
                "continue": made[2],
                "handoff": handoff,
                "report": report,
                "message": "The ritual reached its end and the run is closed." + why,
            }
        if kind == "script-run":
            return self.perform_script(action, sf, state)
        if kind == "advised":
            return self.perform_advised(action, sf, state)
        if kind == "worker" and action.get("branch") == ADVISOR_BRANCH:
            return self.perform_advisor(action, sf, state)
        if kind == "ask":
            return self.perform_ask(action, sf, state)
        if kind == "workers":
            return self.perform_workers(action, sf, state)
        return self.perform_worker(action, sf, state)

    def ended_by(self, state) -> str:
        """Why the last script step sent the run to its end, when it refused or found its inputs stale; else ""."""
        ran = _ran(state.events)
        try:
            result = run_dir.result_file(ran[-1]["step"], state.opened["ritual"])
            doc = json.loads(run_dir.read_regular_text(self.root / result))
            outcome, fields = doc["outcome"], doc["fields"]
        except (IndexError, OSError, ValueError, KeyError, TypeError):
            return ""
        if outcome not in ("refused", "stale") or not isinstance(fields, dict):
            return ""
        lines = [f" The {ran[-1]['step']} step ended it: {outcome}."]
        for key in ("reason-code", "changed", "remedy"):
            for value in fields.get(key) or []:
                if isinstance(value, str) and value.strip():
                    lines.append(f"{key}: {safe(value)[:400]}")
        return "\n".join(lines)

    def last_report(self, state) -> str | None:
        """The `report` lines the last script step left in its result, joined by a newline in order, or None when
        it left none, or any value is not a text free of control, format and separator characters."""
        ran = _ran(state.events)
        if not ran:
            return None
        try:
            result = run_dir.result_file(ran[-1]["step"], state.opened["ritual"])
            doc = json.loads(run_dir.read_regular_text(self.root / result))
            values = doc["fields"]["report"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not isinstance(values, list) or not values:
            return None
        for text in values:
            if not isinstance(text, str) or any(unicodedata.category(c) in UNSAFE_CATEGORIES for c in text):
                return None
        return "\n".join(values)

    def last_result(self, state) -> tuple[str | None, list[str], str | None]:
        """(parent, closed-stuck parents, what comes next) from the result the last script step left in the run
        directory. Only a created, adopted or approved result names a parent; only an approved one can name what
        comes next, from its `continue` field."""
        ran = _ran(state.events)
        if not ran:
            return None, [], None
        try:
            result = run_dir.result_file(ran[-1]["step"], state.opened["ritual"])
            doc = json.loads(run_dir.read_regular_text(self.root / result))
            fields = doc["fields"]
            if doc["outcome"] not in ("created", "adopted", "approved", "unshipped"):
                return None, [], None
            parent = fields["parent"][0]
            if doc["outcome"] == "unshipped" and not (
                isinstance(parent, str) and parent.startswith("task/") and events.NAME_RE.fullmatch(parent[5:])
            ):
                return None, [], None
            stuck = [w.split(" | ")[1] for w in fields.get("write", []) if w.startswith("close-stuck | ")]
            nxt = fields["continue"][0] if doc["outcome"] == "approved" and fields.get("continue") else None
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return None, [], None
        return parent, stuck, nxt

    def last_handoff(self, state, parent: str | None) -> str | None:
        """The one command the session hands the operator at the end, built here from the last script step's
        stored result and never from text a worker or a record wrote: portage's attended pull request create
        when the run ended on an unshipped slice (`parent` is then its validated name), or `/craft:distill
        spec/NAME` when the finish step recorded the spec complete, NAME being the run's own spec."""
        ran = _ran(state.events)
        if not ran:
            return None
        try:
            result = run_dir.result_file(ran[-1]["step"], state.opened["ritual"])
            doc = json.loads(run_dir.read_regular_text(self.root / result))
            outcome, fields = doc["outcome"], doc["fields"]
            recorded = fields["result"] if outcome == "finished" else None
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if outcome == "unshipped" and parent is not None:
            return PULL_REQUEST_HANDOFF
        spec = state.opened["spec"]
        if recorded == ["complete"] and events.NAME_RE.fullmatch(spec):
            return f"/craft:distill spec/{spec}"
        return None

    def run_script(self, script: str, step: dict, state) -> subprocess.CompletedProcess:
        """Run a step's script (its `script`, or an ask's `render`) with the argv every script gets."""
        args = ["--repo", self.a.repo, "--run", self.runid, "--step", step["name"], "--spec", state.opened["spec"]]
        if self.a.vault:
            args += ["--vault", self.a.vault]
        return self.seams.script(self.scripts_dir / script, args)

    def script_failed(self, step: dict, script: str, state, code: str | None = None) -> dict:
        data = {"outcome": SCRIPT_FAILED, **({"reason": code} if code else {})}
        self.emit("preparation-step", data, state, branch=SCRIPT_BRANCH, attempt=1)
        parked = _park("script-failed", step["name"], script=script, **({"code": code} if code else {}))
        return {**parked, "message": describe(parked)}

    def ask_unwritable(self, step: dict, state, step_dir: Path) -> dict:
        self.emit(
            "preparation-step",
            {"outcome": SCRIPT_FAILED, "reason": "ask-file-unwritable"},
            state,
            branch=SCRIPT_BRANCH,
            attempt=1,
        )
        parked = _park(
            "script-failed", step["name"], code="ask-file-unwritable", step_dir=f"{run_dir.STEPS_DIR}/{step_dir.name}"
        )
        return {**parked, "message": describe(parked)}

    def perform_script(self, action, sf, state):
        step = sf["steps"][action["step"]]
        if action["phase"] == "begin":
            self.begin(step, SCRIPT_BRANCH, state)
            return None
        try:
            done = self.run_script(step["script"], step, state)
            result = _last_json_line(done.stdout) if done.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            result = None
        outcome = result.get("outcome") if isinstance(result, dict) else None
        item = result.get("item") if isinstance(result, dict) else None
        if not (isinstance(outcome, str) and run_dir.OUTCOME_RE.fullmatch(outcome)) or (
            item is not None and not (isinstance(item, str) and events.NAME_RE.fullmatch(item))
        ):
            return self.script_failed(step, step["script"], state)
        data = {"outcome": outcome, **({"item": item} if item is not None else {})}
        self.emit("preparation-step", data, state, branch=SCRIPT_BRANCH, attempt=1)
        self.emit(
            "attempt-verdict", {"verdict": "valid", "reason": "script-ran"}, state, branch=SCRIPT_BRANCH, attempt=1
        )
        return None

    def perform_ask(self, action, sf, state):
        step = sf["steps"][action["step"]]
        if action["phase"] == "begin":
            if step["advisor"]:
                self.begin_advised(step, state)
            else:
                self.begin(step, ASK_BRANCH, state)
            return None
        step_dir = self.root / run_dir.STEPS_DIR / f"{state.seq:04d}-{state.step}"
        message = step_dir / "ask.md"
        if action["phase"] == "advised":
            return self.present_advised(action, step, state, step_dir)
        questions = None
        if action["phase"] == "present":
            if step["render"]:
                try:
                    done = self.run_script(step["render"], step, state)
                    body = done.stdout if done.returncode == 0 else ""
                except (OSError, subprocess.TimeoutExpired):
                    body = ""
                if not body.strip():
                    return self.script_failed(step, step["render"], state)
                if step["form"]:
                    try:
                        body, questions = validate_questions(body)
                    except QuestionsInvalid as bad:
                        return self.script_failed(step, step["render"], state, bad.code)
            else:
                body = render_ask(step, state, self.root, self.a.steps)
            try:
                _write_file(message, body.encode("utf-8"))
            except QuestionsInvalid:
                return self.ask_unwritable(step, state, step_dir)
            raw = message.read_bytes()
            rel = f"{run_dir.STEPS_DIR}/{step_dir.name}"
            data = {"messagepath": f"{rel}/ask.md", "messagesha": events.short_hash(raw)}
            if questions is not None:
                kept = json.dumps(questions).encode("utf-8")
                try:
                    _write_file(step_dir / QUESTIONS_FILE, kept, sync=True)
                except QuestionsInvalid:
                    return self.ask_unwritable(step, state, step_dir)
                data |= {"questionspath": f"{rel}/{QUESTIONS_FILE}", "questionssha": events.short_hash(kept)}
            self.emit("ask", data, state, branch=ASK_BRANCH, attempt=1)
            if step["advisor"]:
                return None
        elif step["form"]:
            questions = self.shown_questions(state)
        out = {
            "action": "ask",
            "step": step["name"],
            "seq": state.seq,
            "message_file": str(message),
            "outcomes": list(step["outcomes"]),
            "answer_kinds": answer_kinds(step),
        }
        if questions is not None:
            out["questions"] = questions
        return out

    # -- the stop advisor ----------------------------------------------------

    def advisor_words(self, state, attempt: int) -> list[dict]:
        """The operator's words at the current stop visit that the advisor's attempt is given, oldest first."""
        return [
            e for e in state.events
            if _kind(e) == "operator-words" and e["seq"] == state.seq and e["attempt"] <= attempt
        ]

    def advisor_file(self, seq: int, step: str, attempt: int, outcome: str) -> Path:
        return self.root.joinpath(
            run_dir.STEPS_DIR, f"{seq:04d}-{step}", ADVISOR_BRANCH, f"attempt-{attempt}", ADVISOR_OUTCOMES[outcome]
        )

    def advisor_results(self, events_: list[dict]) -> list[tuple[dict, str, dict]]:
        """Every valid advisor attempt in events_, in order: its verdict event, the outcome it reported and the file
        that outcome left. An attempt whose file cannot be read back is left out."""
        reported = {
            (e["seq"], e["attempt"]): e["data"]["outcome"]
            for e in events_
            if _kind(e) == "report-outcome" and e["branch"] == ADVISOR_BRANCH
        }
        found = []
        for e in events_:
            if _kind(e) != "attempt-verdict" or e["branch"] != ADVISOR_BRANCH or e["data"]["verdict"] != "valid":
                continue
            outcome = reported.get((e["seq"], e["attempt"]))
            if outcome not in ADVISOR_OUTCOMES:
                continue
            try:
                advisor_path = self.advisor_file(e["seq"], e["step"], e["attempt"], outcome)
                doc = json.loads(run_dir.read_regular_text(advisor_path))
            except REPORT_UNREADABLE:
                continue
            if isinstance(doc, dict):
                found.append((e, outcome, doc))
        return found

    def apply_tier_raises(self, state) -> None:
        """Raise the run's tier (tier.py's `tier.json`) to each tier a valid advisor file named, in the order the
        advisor wrote them; tier.py ignores a raise that would lower it."""
        for _, _, doc in self.advisor_results(state.events):
            raised = doc.get("tier")
            if isinstance(raised, dict) and raised.get("tier") in tier.TIERS:
                tier.raise_to(self.root, raised["tier"], str(raised.get("reason") or ""))

    def write_call_log(self, state) -> list[dict]:
        """Rewrite the run's call log from every valid advisor attempt: one JSON line per call the advisor made,
        taken or left to the operator. Returns the calls."""
        calls = [
            {
                "stop": e["step"],
                "seq": e["seq"],
                **{k: call[k] for k in ("call", "rested_on", "odds", "cost", "decided")},
            }
            for e, _, doc in self.advisor_results(state.events)
            for call in doc.get("calls") or []
            if isinstance(call, dict)
        ]
        if calls or (self.root / CALL_LOG).exists():
            body = "".join(json.dumps(c) + "\n" for c in calls)
            _write_file(self.root / CALL_LOG, body.encode("utf-8"))
        return calls

    def write_advisor_inputs(self, step: dict, state, attempt: int, mode: str) -> Path:
        """The one file the advisor reads first: the stop, its message, what it may answer, and the operator's
        words and the advisor's own earlier questions at this visit."""
        step_dir = self.root / run_dir.STEPS_DIR / f"{state.seq:04d}-{state.step}"
        earlier = [
            str(self.advisor_file(e["seq"], e["step"], e["attempt"], outcome))
            for e, outcome, _ in self.advisor_results(state.events)
            if e["seq"] == state.seq and e["attempt"] < attempt and outcome != "decided"
        ]
        doc = {
            "stop": step["name"],
            "stop_kind": advisor_run(step)[0],
            "message_file": str(step_dir / "ask.md"),
            "mode": mode,
            "answer_kinds": [k for k in answer_kinds(step) if k != "stop" and k in step["outcomes"]],
            "words": [str(self.root / e["data"]["wordspath"]) for e in self.advisor_words(state, attempt)],
            "earlier": earlier,
            "tier": tier.current(self.root),
        }
        path = step_dir / ADVISOR_INPUTS
        _write_file(path, json.dumps(doc, indent=2).encode("utf-8"))
        return path

    def perform_advisor(self, action, sf, state):
        step = sf["steps"][action["step"]]
        spec, phase, attempt = step["advisor"], action["phase"], action["attempt"]
        if phase in ("retry", "again"):
            self.rd("retry", "--branch", ADVISOR_BRANCH, *(["--again"] if phase == "again" else []))
            return None
        _, wanted, effort = advisor_run(step)
        dispatch = self.dispatch(spec["agent"], "ordinary", wanted, effort)
        if dispatch is None:
            return self.refused(step, spec["agent"])
        inputs_file = self.write_advisor_inputs(step, state, attempt, action["mode"])
        model = self.emit_started(spec, state, attempt, dispatch) if phase == "dispatch" else wanted
        out = {
            "action": "worker",
            "step": step["name"],
            "seq": state.seq,
            **self.branch_output(step, spec, state, attempt, model, dispatch, resumed=phase == "resume"),
            "effort": effort,
            "says": advisor_says(step),
            "outcomes": list(ADVISOR_OUTCOMES),
            "success": list(ADVISOR_OUTCOMES),
            "requires": {},
        }
        out["inputs"]["advisor_inputs"] = str(inputs_file)
        return out

    def perform_advised(self, action, sf, state):
        """Record the answer the advisor wrote as the stop's answer: its own when the operator gave no words at this
        visit, else the operator's, with their words kept beside it."""
        decided_path = self.advisor_file(state.seq, state.step, action["attempt"], "decided")
        doc = json.loads(run_dir.read_regular_text(decided_path))
        raw = doc["text"].encode("utf-8")
        rel = self.store("answers", f"{state.seq:04d}-{doc['kind']}", raw)
        data = {"akind": doc["kind"], "outcome": doc["kind"], "answerpath": rel, "answersha": events.short_hash(raw)}
        words = self.advisor_words(state, action["attempt"])
        if words:
            data |= {"answeredby": "operator", "wordspath": words[-1]["data"]["wordspath"],
                     "wordssha": words[-1]["data"]["wordssha"]}
        else:
            data["answeredby"] = "advisor"
        self.emit("operator-answer", data, state, branch=ASK_BRANCH, attempt=1)
        b = state.branches.get(ASK_BRANCH)
        if b is not None and b.open:
            self.emit(
                "attempt-verdict", {"verdict": "valid", "reason": "answered"}, state, branch=ASK_BRANCH, attempt=b.last
            )
        state = self.read()
        self.apply_tier_raises(state)
        self.write_call_log(state)
        return None

    def present_advised(self, action, step, state, step_dir: Path) -> dict:
        """The stop as the operator sees it once the advisor has had its turn: what the advisor needs (or why it
        is the operator's turn) above the stop's own message."""
        why, attempt = action["advisor"], action["attempt"]
        if why in ("escalated", "followup"):
            doc = json.loads(run_dir.read_regular_text(self.advisor_file(state.seq, state.step, attempt, why)))
            head = _say_escalation(doc) if why == "escalated" else _say_followup(doc)
            self.apply_tier_raises(state)
        elif why == "capped":
            head = (
                "## This stop is yours\n\n"
                f"The stop advisor has answered this stop {ADVISOR_ANSWER_CAP} times since you last answered, so it "
                "hands it to you rather than going round again. Say in your own words what should happen; the advisor "
                "turns your words into the stop's answer.\n"
            )
        else:
            failed = state.branches[ADVISOR_BRANCH].verdicts[attempt]["data"]
            head = (
                "## The stop advisor could not settle this stop\n\n"
                f"Its attempts failed their check (the last time: {failed['reason']}). Answer the stop yourself, by "
                f"one of: {', '.join(answer_kinds(step))}.\n"
            )
        self.write_call_log(state)
        ask_md = run_dir.read_regular_text(step_dir / "ask.md")
        message = step_dir / f"advised-{attempt}-{why}.md"
        _write_file(message, (head + "\n---\n\n" + ask_md).encode("utf-8"))
        return {
            "action": "ask",
            "step": step["name"],
            "seq": state.seq,
            "message_file": str(message),
            "outcomes": list(step["outcomes"]),
            "answer_kinds": answer_kinds(step),
            "answer_with": action["answer_with"],
            "advisor": why,
        } | ({"questions": self.shown_questions(state)} if step.get("form") == "questions" else {})

    def cmd_words(self) -> int:
        """Store the operator's own words at a stop the advisor handed them, for the advisor to turn into the
        stop's answer."""
        state = self.read()
        sf = self.stepfile()
        action = next_action(state.events, sf, self.records(sf, state)) if not state.closed else {}
        if action.get("action") != "ask" or action.get("answer_with") != "words":
            raise EngineRefusal(
                "no-advised-ask",
                "no stop is waiting on the operator's own words",
                "run next to see where the run is; a stop with no advisor is answered with answer",
            )
        raw = self.read_file(self.a.file)
        if not raw.strip():
            raise EngineRefusal("words-empty", "the words file is empty", "write the operator's words into it")
        rel = self.store("words", f"{state.seq:04d}-words", raw)
        last = state.branches[ADVISOR_BRANCH].last
        given_to = last if action["advisor"] == "capped" else last + 1
        self.emit(
            "operator-words",
            {"wordspath": rel, "wordssha": events.short_hash(raw)},
            state,
            branch=ADVISOR_BRANCH,
            attempt=given_to,
        )
        return self.say(
            {
                "run": self.runid,
                "stored": rel,
                "message": "The operator's words are recorded; the stop advisor turns them into the stop's answer. "
                "Run next.",
            }
        )

    def shown_questions(self, state) -> list[dict]:
        """The questions the current ask step presented, read back through `read_questions` against the hash its
        `ask` event recorded."""
        asked = [e for e in state.events if _kind(e) == "ask" and e["seq"] == state.seq]
        step_dir = self.root / run_dir.STEPS_DIR / f"{state.seq:04d}-{state.step}"
        return read_questions(step_dir, asked[-1]["data"].get("questionssha") if asked else None)

    def dispatch(self, role: str, kind: str, model: str | None, effort: str | None = None):
        if effort is None:
            return self.seams.dispatch(role, kind, model)
        return self.seams.dispatch(role, kind, model, effort)

    def perform_worker(self, action, sf, state):
        step = sf["steps"][action["step"]]
        phase = action["phase"]
        if phase == "retry":
            self.rd("retry", "--branch", WORKER_BRANCH)
            return None
        dispatch = self.dispatch(step["agent"], "ordinary", action["model"])
        if dispatch is None:
            return self.refused(step, step["agent"])
        if phase == "begin":
            self.begin(step, WORKER_BRANCH, state)
            state = self.read()
            return self.start_worker(step, state, 1, dispatch, action.get("item"))
        if phase == "dispatch":
            return self.start_worker(step, state, action["attempt"], dispatch, action.get("item"))
        return self.worker_output(step, state, action["attempt"], action["model"], dispatch, resumed=True)

    def perform_workers(self, action, sf, state):
        """A group step: every branch is dispatched before any is recorded, so a refused role starts none of them."""
        step = sf["steps"][action["step"]]
        entries, phase = action["branches"], action["phase"]
        if phase == "retry":
            for entry in entries:
                self.rd("retry", "--branch", entry["branch"])
            return None
        dispatches = {}
        for entry in entries:
            dispatches[entry["branch"]] = self.dispatch(entry["agent"], "ordinary", entry["model"])
            if dispatches[entry["branch"]] is None:
                return self.refused(step, entry["agent"])
        if phase == "begin":
            self.begin(step, ",".join(e["branch"] for e in entries), state)
            state = self.read()
        specs = {b["name"]: b for b in step["branches"]}
        listed = []
        for entry in entries:
            name, dispatch = entry["branch"], dispatches[entry["branch"]]
            resumed = entry["phase"] == "resume"
            model = entry["model"] if resumed else self.emit_started(specs[name], state, entry["attempt"], dispatch)
            listed.append(
                self.branch_output(
                    step, specs[name], state, entry["attempt"], model, dispatch, resumed=resumed
                )
            )
        return {
            "action": "workers",
            "step": step["name"],
            "seq": state.seq,
            "branches": listed,
            "outcomes": list(step["outcomes"]),
            "success": list(step["success"]),
            "requires": {k: list(v) for k, v in step["requires"].items()},
        }

    def refused(self, step: dict, role: str) -> dict:
        parked = _park("dispatch-refused", step["name"], role=role)
        return {**parked, "message": describe(parked)}

    def emit_started(self, spec: dict, state, attempt: int, dispatch) -> str:
        """Record that the branch's worker was started; the model it runs on."""
        model = dispatch["model"] or DEFAULT_MODEL
        self.emit(
            "worker-started",
            {"role": spec["agent"], "model": model, "wkind": "ordinary"},
            state,
            branch=spec["name"],
            attempt=attempt,
        )
        if attempt == 1:
            self.mark_denials(state.seq)
        return model

    def mark_denials(self, seq: int) -> None:
        """Note how long the denial log is as the step visit at `seq` starts its worker, so a failure that routes on
        names only a denial given since. The note is a diagnostic: when it cannot be written the failure names the
        role's latest denial of the whole log."""
        try:
            self.store(MARKS_FOLDER, f"{seq:04d}-denials-mark", str(worker_guard.denials_size(self.root)).encode())
        except (EngineRefusal, OSError):
            pass

    def denials_mark(self, seq: int) -> int:
        marks = sorted((self.root / MARKS_FOLDER).glob(f"{seq:04d}-denials-mark-*.txt"), key=_mark_number)
        try:
            return int(run_dir.read_regular_text(marks[-1])) if marks else 0
        except (OSError, ValueError):
            return 0

    def start_worker(self, step, state, attempt, dispatch, item):
        model = self.emit_started(_branch_specs(step)[0], state, attempt, dispatch)
        return self.worker_output(step, state, attempt, model, dispatch, resumed=False, item=item)

    def branch_output(self, step, spec, state, attempt, model, dispatch, *, resumed, item=None) -> dict:
        """What the session needs to start one branch's worker."""
        attempt_dir = self.attempt_dir(state, spec["name"], attempt)
        inputs = {
            "run_dir": str(self.root),
            "attempt_dir": str(attempt_dir),
            "step_file": str(attempt_dir.parents[1] / run_dir.STEP_FILE),
            "report_file": str(attempt_dir / run_dir.REPORT_FILE),
            "full_report": str(attempt_dir / "full.md"),
        }
        if item is None:
            item = _item_for(step["name"], state.events, self.stepfile())
        if item is not None:
            inputs["item"] = item
        inputs.update(self.answer_pointer(state))
        inputs.update(self.answer_history(state))
        failure = self.previous_failure(step, state, attempt, spec["name"])
        if failure is not None:
            inputs["previous_failure"] = failure
        return {
            "branch": spec["name"],
            "attempt": attempt,
            "agent": spec["agent"],
            "model": model,
            "retry": attempt > 1,
            "resumed": resumed,
            "dispatch": dispatch,
            "procedure": [str(self.agents_dir.parent / rel) for rel in spec["procedure"]],
            "inputs": inputs,
        }

    def worker_output(self, step, state, attempt, model, dispatch, *, resumed, item=None):
        return {
            "action": "worker",
            "step": step["name"],
            "seq": state.seq,
            **self.branch_output(
                step, _branch_specs(step)[0], state, attempt, model, dispatch, resumed=resumed, item=item
            ),
            "outcomes": list(step["outcomes"]),
            "success": list(step["success"]),
            "requires": {k: list(v) for k, v in step["requires"].items()},
        }

    def previous_failure(self, step, state, attempt, branch=WORKER_BRANCH) -> dict | None:
        """The reason-code of the attempt before this one, when it failed, what to change, and the file check's own
        reason when a file check refused it: a retry is otherwise handed exactly what the failed attempt had, and
        repeats its mistake."""
        failed = [
            e for e in state.events
            if _kind(e) == "attempt-verdict" and e["seq"] == state.seq and e["branch"] == branch
            and e["attempt"] == attempt - 1 and e["data"]["verdict"] == "failed"
        ]
        if not failed:
            return None
        code = failed[-1]["data"]["reason"]
        return {
            "reason_code": code,
            "remedy": run_dir.remedy_for(
                code, [ADVISOR_CHECK] if branch == ADVISOR_BRANCH else step["file_checks"].values()
            ),
            "detail": failed[-1]["data"].get("detail"),
        }

    def answer_pointer(self, state) -> dict:
        """`answer_file` and `answer_kind` of the latest ask the operator answered before this step: the stored
        words a fresh worker follows or says why it cannot. Steps between the ask and this one do not hide it."""
        answers = [e for e in state.events if _kind(e) == "operator-answer" and e["seq"] < state.seq]
        if not answers:
            return {}
        data = max(answers, key=lambda e: (e["seq"], e.get("attempt", 0)))["data"]
        return {"answer_file": str(self.root / data["answerpath"]), "answer_kind": data["akind"]}

    def answer_history(self, state) -> dict:
        """`answer_history`: every answer the operator stored before this step, oldest first, each as
        `{answer_file, answer_kind}`, so a worker can honour a ruling an earlier answer gave that a later one did not
        repeat. Empty when no answer was stored, as `answer_pointer` is."""
        answers = sorted(
            (e for e in state.events if _kind(e) == "operator-answer" and e["seq"] < state.seq),
            key=lambda e: (e["seq"], e.get("attempt", 0)),
        )
        if not answers:
            return {}
        return {
            "answer_history": [
                {"answer_file": str(self.root / e["data"]["answerpath"]), "answer_kind": e["data"]["akind"]}
                for e in answers
            ]
        }

    # -- returned ----------------------------------------------------------

    def cmd_returned(self) -> int:
        worker_id = self.a.worker_id
        if not isinstance(worker_id, str) or not WORKER_ID_RE.fullmatch(worker_id):
            raise EngineRefusal(
                "unsafe-worker-id", "the worker id is not a safe name", "pass the id the harness gave the worker"
            )
        branch = self.a.branch
        if not run_dir.STEP_RE.fullmatch(branch):
            raise EngineRefusal("usage", f"--branch {branch[:40]!r} is not a safe branch name")
        attempt = self.a.attempt
        if branch != ONEOFF_BRANCH and attempt is None:
            raise EngineRefusal(
                "usage",
                "--attempt is required for a worker branch",
                "pass --attempt with the attempt the worker action printed for the branch",
            )
        state = self.read()
        sf = self.stepfile()
        if state.closed:
            raise EngineRefusal("run-closed", "the run is closed", "open a new run")
        if branch == ONEOFF_BRANCH:
            return self.oneoff_returned(worker_id, state)
        b = self.check_attempt_open(state, sf, branch, attempt)
        if self.seams.running(worker_id) is True:
            return self.still_running(branch, b.last)
        usage = normalize_usage(self.seams.usage(worker_id))
        with self.run_locked():
            state = self.read()
            self.refuse_closed(state)
            self.check_attempt_open(state, sf, branch, attempt)
            self.emit_locked(
                "worker-finished", {"workerid": worker_id, "usage": usage}, state, branch=branch, attempt=attempt
            )
        fields = self.rd("check", "--branch", branch, "--attempt", str(attempt), "--context", "returned")
        verdict, reason = fields["verdict"], fields["reason"]
        out = {"verdict": verdict, "reason": reason, "branch": branch, "attempt": attempt}
        state = self.read()
        if verdict == "valid":
            outcome = self.record_outcome(branch, attempt, settle_changed=False)
            out.update(outcome=outcome, message=f"The report is valid and says {outcome}. Run next.")
            return self.say(out)
        if branch == ADVISOR_BRANCH:
            out["message"] = (
                f"The stop advisor's files at step {state.step} failed their check ({reason}). No record changed. "
                "Run next."
            )
            return self.say(out)
        label = f" (branch {branch})" if branch != WORKER_BRANCH else ""
        if not _parks_after(v["data"] for v in state.branches[branch].verdicts.values()):
            model = retry_model(state.events, state.step, branch)
            self.rd("retry", "--branch", branch)
            out["retry"] = {"attempt": b.last + 1, "model": model}
            out["message"] = (
                f"The report at step {state.step}{label} failed its check ({reason}). The step starts again as attempt "
                f"{b.last + 1}"
                + (f" on the stronger model ({model})" if model != DEFAULT_MODEL else "")
                + ". No record changed. Run next."
            )
            return self.say(out)
        target = sf["steps"][state.step]["on_failure"]
        if target:
            out["route"] = target
            denial = worker_guard.latest_denial(
                self.root, _branch_specs(sf["steps"][state.step])[0]["agent"], self.denials_mark(state.seq)
            )
            if denial:
                try:
                    self.store(worker_guard.FAILURE_DENIALS_FOLDER, f"{state.seq:04d}-denial", denial.encode())
                    out["denial"] = denial
                except (EngineRefusal, OSError):
                    denial = None
            out["message"] = (
                f"The report at step {state.step} failed its check ({reason}) and its retries are over. The run goes "
                f"on to step {target} instead, which starts at its first attempt. No record changed."
                f"{_denial_sentence(denial)} Run next."
            )
            return self.say(out)
        task = self.task(state)
        recorded = self.block_task(task, reason) if task else False
        out["blocked"] = {"task": task, "recorded": recorded}
        if task and recorded:
            changed = f"Task {task} is now blocked with the reason {reason}."
        elif task:
            changed = (
                f"Task {task} could not be blocked, so no record changed; block it by hand with the reason {reason}."
            )
        else:
            changed = "The run has no task, so no record changed."
        out["message"] = (
            f"The worker at step {state.step}{label} failed its check {b.last} times (the last time: {reason}). "
            f"{changed} "
            "Tell the operator, read the reports under the run directory, then decide whether to restart the step."
        )
        return self.say(out)

    def check_attempt_open(self, state, sf, branch: str, attempt: int):
        """The branch of `state` when `attempt` is its newest attempt and still open at the current step; else the
        refusal `returned` gives. `returned` asks it again under the lock it writes under."""
        b = state.branches.get(branch)
        step = sf["steps"].get(state.step)
        if b is not None and attempt != b.last:
            raise EngineRefusal(
                "stale-attempt",
                f"attempt {attempt} of branch {branch} is not its newest attempt ({b.last}); nothing was recorded",
                "run next to see the attempt now open; a worker of an earlier attempt records nothing",
            )
        if b is None or not b.open or step is None:
            raise EngineRefusal(
                "no-open-attempt",
                f"branch {branch} has no open attempt at the current step",
                "run next to see where the run is",
            )
        return b

    def report_outcome(self, state, branch: str, attempt: int) -> tuple[str, dict]:
        """The outcome the valid report of `branch`'s `attempt` names, and the data of its `report-outcome` event."""
        parts = run_dir._attempt_parts(state, branch, attempt)
        folder = self.root.joinpath(*parts)
        for i in range(len(parts)):
            if os.path.islink(self.root.joinpath(*parts[: i + 1])):
                raise OSError(f"{self.root.joinpath(*parts[: i + 1])} is a symlink")
        try:
            report = run_dir._read_regular(folder / run_dir.REPORT_FILE, run_dir.REPORT_MAX_BYTES)
        except run_dir._TooLarge:
            raise ValueError("the report is over the size cap") from None
        if report is None:
            raise OSError("the report is absent or not a regular file")
        outcome = json.loads(report)["outcome"]
        data = {
            "outcome": outcome,
            "reportpath": run_dir._rel(parts, run_dir.REPORT_FILE),
            "reportsha": events.short_hash(report),
        }
        return outcome, data

    def report_changed_refusal(self, branch: str, attempt: int) -> EngineRefusal:
        """What `returned` refuses with when the report is no longer the one the verdict checked."""
        return EngineRefusal(
            REPORT_CHANGED,
            f"the report of branch {branch} attempt {attempt} changed after its check or cannot be read; "
            "no outcome was recorded",
            f"run resume --confirm: it counts the attempt as failed ({REPORT_CHANGED}), and next then starts the "
            "step again",
        )

    def still_running(self, branch: str, attempt: int) -> int:
        """The answer to a `returned` that came while the harness says the worker still runs: nothing is
        recorded and no attempt is spent, so the same call made once the worker has finished is checked as usual."""
        return self.say(
            {
                "run": self.runid,
                "verdict": "running",
                "branch": branch,
                "attempt": attempt,
                "message": (
                    "The worker is still running; its launch is not its finish. Nothing was recorded. Wait for the "
                    "harness to say it has finished, then run returned again with the same worker id."
                ),
            }
        )

    def check_oneoff_returnable(self, worker_id: str, state) -> None:
        if not open_oneoffs(state.events, state.seq):
            raise EngineRefusal(
                "no-open-attempt",
                "no one-off worker is waiting to be recorded as returned",
                "run oneoff to start one first",
            )
        if any(_kind(e) == "worker-finished" and e["data"].get("workerid") == worker_id for e in state.events):
            raise EngineRefusal(
                "worker-already-recorded",
                "that worker id already has its usage recorded in this run",
                "pass the id the harness gave the one-off worker",
            )

    def oneoff_returned(self, worker_id: str, state) -> int:
        """Record the usage of a one-off worker the session started: a `worker-finished` event on the oneoff
        branch, nothing else (a one-off has no report to check and no step to route). The harness is asked before
        the lock; the one-off still being open and the worker id not yet recorded are checked again on the log read
        inside it."""
        self.check_oneoff_returnable(worker_id, state)
        if self.seams.running(worker_id) is True:
            return self.still_running(ONEOFF_BRANCH, 0)
        usage = normalize_usage(self.seams.usage(worker_id))
        with self.run_locked():
            state = self.read()
            self.refuse_closed(state)
            self.check_oneoff_returnable(worker_id, state)
            here = [e for e in state.events if e["seq"] == state.seq and e["branch"] == ONEOFF_BRANCH]
            role = next(e["data"]["role"] for e in reversed(here) if _kind(e) == "worker-started")
            marks = sorted((self.root / "oneoff").glob(f"{state.seq:04d}-denials-mark-*.txt"), key=_mark_number)
            since = int(marks[-1].read_text()) if marks else 0
            denied = _denial_sentence(worker_guard.latest_denial(self.root, role, since))
            self.emit_locked(
                "worker-finished", {"workerid": worker_id, "usage": usage}, state, branch=ONEOFF_BRANCH, attempt=0,
                step=state.step or "oneoff",
            )
        return self.say(
            {
                "run": self.runid,
                "verdict": "recorded",
                "branch": ONEOFF_BRANCH,
                "message": "The one-off worker's usage is recorded. Nothing to run next for it." + denied,
            }
        )

    def block_task(self, task: str, reason: str) -> bool:
        runner = self.runner or events.lore_runner
        try:
            done = runner(
                [
                    "record",
                    "update",
                    f"task/{task}",
                    "--status",
                    "blocked",
                    "--annotation",
                    f"craft/blocked-reason={reason}",
                ]
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return done.returncode == 0

    # -- the operator's words ----------------------------------------------

    def read_file(self, path: str) -> bytes:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            raise EngineRefusal(
                "file-unreadable", f"cannot read {path[:60]!r}", "pass the path of a regular file"
            ) from None
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise EngineRefusal(
                    "file-unreadable", f"{path[:60]!r} is not a regular file", "pass the path of a regular file"
                )
            data = b""
            while chunk := os.read(fd, 1 << 16):
                data += chunk
                if len(data) > MAX_INPUT_BYTES:
                    raise EngineRefusal("too-large", f"{path[:60]!r} is over {MAX_INPUT_BYTES} bytes", "shorten it")
            return data
        finally:
            os.close(fd)

    def store(self, folder: str, name: str, raw: bytes) -> str:
        directory = self.root / folder
        try:
            os.mkdir(directory, 0o700)
        except FileExistsError:
            pass
        if directory.is_symlink() or not directory.is_dir():
            raise EngineRefusal("symlink", f"{folder} under the run directory is not a plain folder")
        n = 1
        while True:
            target = directory / f"{name}-{n}.txt"
            try:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                break
            except FileExistsError:
                n += 1
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        return f"{folder}/{target.name}"

    def cmd_answer(self) -> int:
        state = self.read()
        sf = self.stepfile()
        step = sf["steps"].get(state.step)
        answered = any(_kind(e) == "operator-answer" and e["seq"] == state.seq for e in state.events)
        if state.closed or step is None or step["kind"] != "ask" or answered:
            raise EngineRefusal("no-ask-open", "no ask is waiting for an answer", "run next to see where the run is")
        if self.a.kind == "answers" and not step["form"]:
            raise EngineRefusal(
                "no-questions-asked",
                f"step {step['name']} asked no questions, so there is no reply to record",
                f"answer with one of: {' '.join(answer_kinds(step))}",
            )
        if self.a.kind == "answers" and not any(_kind(e) == "ask" and e["seq"] == state.seq for e in state.events):
            raise EngineRefusal(
                "no-questions-asked",
                f"step {step['name']} has not shown its questions yet, so there is no reply to record",
                "run next to render the questions, then answer",
            )
        outcome = self.a.outcome or (self.a.kind if self.a.kind in step["outcomes"] else None)
        if outcome is None and self.a.kind != "stop":
            raise EngineRefusal(
                "outcome-unknown",
                f"answer kind {self.a.kind} names no outcome of step {step['name']}",
                f"pass --outcome one of: {' '.join(step['outcomes'])}",
            )
        if outcome is not None and outcome not in step["outcomes"]:
            raise EngineRefusal(
                "outcome-unknown",
                f"{outcome[:40]!r} is not an outcome of step {step['name']}",
                f"pass --outcome one of: {' '.join(step['outcomes'])}",
            )
        raw = self.read_file(self.a.file)
        if self.a.kind == "answers":
            validate_answers(raw, self.shown_questions(state))
        rel = self.store("answers", f"{state.seq:04d}-{self.a.kind}", raw)
        data = {"akind": self.a.kind, "answerpath": rel, "answersha": events.short_hash(raw)}
        if outcome is not None:
            data["outcome"] = outcome
        self.emit("operator-answer", data, state, branch=ASK_BRANCH, attempt=1)
        b = state.branches.get(ASK_BRANCH)
        if b is not None and b.open:
            self.emit(
                "attempt-verdict", {"verdict": "valid", "reason": "answered"}, state, branch=ASK_BRANCH, attempt=b.last
            )
        return self.say(
            {
                "run": self.runid,
                "answered": self.a.kind,
                "outcome": outcome,
                "stored": rel,
                "message": "The answer is recorded. Run next.",
            }
        )

    def cmd_resume(self) -> int:
        confirmed = bool(self.a.confirm)
        if self.a.run is None:
            runs = run_dir.list_open_runs(self.ctx, self.a.repo)
            if not runs:
                return self.say(
                    resume_output(
                        "none",
                        confirmed=confirmed,
                        then="stop",
                        message="No run is open here. Start the ritual you want to run.",
                    )
                )
            if len(runs) > 1:
                return self.say(
                    resume_output(
                        "choose-run",
                        confirmed=confirmed,
                        runs=runs,
                        then="stop",
                        message=(
                            f"{len(runs)} runs are open here. Say which one to resume, then run resume --run <run>."
                        ),
                    )
                )
        state = self.read()
        if state.closed:
            raise EngineRefusal("run-closed", "the run is closed", "open a new run")
        since = run_dir._since(self.ctx, state.last_time())
        steps_file = self.ritual_steps_file(state.opened["ritual"])
        plan = self.settlement_plan(state)
        settlements = self.record_settlements(plan) if confirmed else plan
        standing = self.standing(state, steps_file, settlements, since, confirmed)
        message = f"Resuming run {state.opened['runid']}, last active {since} seconds ago."
        reread = [s for s in settlements if s["reason"] == REPORT_CHANGED and s["verdict"] != "failed"]
        if reread:
            names = ", ".join(f"{s['branch']} attempt {s['attempt']}" for s in reread)
            message += (
                f" The report of {names} changed or went missing while resume was reading it ({REPORT_CHANGED}); "
                "resume --confirm judges the attempt again and records what it finds."
            )
        changed = [s for s in settlements if s["reason"] == REPORT_CHANGED and s["verdict"] == "failed"]
        if changed:
            names = ", ".join(f"{s['branch']} attempt {s['attempt']}" for s in changed)
            message += (
                f" The report of {names} changed after its check ({REPORT_CHANGED}), so no outcome was recorded for it"
                + (
                    "; the attempt now counts as failed and next starts the step again."
                    if confirmed
                    else "; resume --confirm counts the attempt as failed, and next then starts the step again."
                )
            )
        if settlements:
            message += (" Recorded: " if confirmed else " Not yet recorded: ") + _say_settlements(settlements) + "."
            if not confirmed:
                message += " Run resume --confirm to record them."
        return self.say(
            resume_output(
                "resume",
                confirmed=confirmed,
                run=state.opened["runid"],
                since_seconds=since,
                steps_file=str(steps_file),
                standing=standing,
                settlements=settlements,
                then="confirm" if plan and not confirmed else "next",
                message=message,
            )
        )

    def standing(self, state, steps_file: Path, settlements: list[dict], since: int, confirmed: bool) -> list[str]:
        """Where the run stands once the settlements are applied, in at most five plain lines: the log read again
        after the writes when `confirmed`, else the log with the planned events added in memory, so the preview and
        the confirmed run describe the same state. Built from the run state, the settlements and `next_action`
        only: no report, answer or record body is read."""
        self.a.steps = str(steps_file)
        sf = self.stepfile([])
        events_ = (
            self.read().events
            if confirmed
            else state.events + planned_events(state, settlements, self.planned_details)
        )
        action = next_action(events_, sf, self.records(sf, state))
        opened = state.opened
        lines = [
            f"Ritual {opened['ritual']} on spec {opened['spec']}.",
            f"At step {state.step}." if state.step else "No step has been entered yet.",
            _say_action(action, events_, sf, state),
            f"The last event was {since} seconds ago.",
        ]
        if not confirmed and settlements:
            lines.append(_say_to_confirm(settlements))
        return lines

    def settlement_plan(self, state) -> list[dict]:
        """What resume would record for the attempts a dead session left open: for each branch of the current step
        whose open attempt had its worker started, the verdict `check --dry-run --context resume` says it would
        record, and for a valid one the outcome of its report. Nothing is written."""
        started = {
            (e["branch"], e["attempt"])
            for e in state.events
            if _kind(e) == "worker-started" and e["seq"] == state.seq
        }
        plan = []
        self.planned_details = {}
        for name, b in state.branches.items():
            if not b.open or (name, b.last) not in started:
                continue
            args = ("--branch", name, "--attempt", str(b.last), "--context", "resume")
            try:
                fields = self.rd("check", *args, "--dry-run")
            except EngineRefusal as refused:
                if refused.code in ALREADY_SETTLED:
                    continue
                raise
            outcome = None
            if fields["verdict"] == "failed":
                attempt_dir = self.root.joinpath(*run_dir._attempt_parts(state, name, b.last))
                detail = run_dir._judge_report(self.ctx, self.a, self.root, state, attempt_dir, "resume")[3]
                if detail is not None:
                    self.planned_details[(name, b.last)] = detail
            if fields["verdict"] == "valid":
                try:
                    outcome = self.report_outcome(state, name, b.last)[0]
                except REPORT_UNREADABLE:
                    plan.append(_settlement(name, b.last, "valid", REPORT_CHANGED, None))
                    continue
            plan.append(_settlement(name, b.last, fields["verdict"], fields["reason"], outcome))
        for name, b in state.branches.items():
            if b.open or not self.outcome_missing(state, name, b.last):
                continue
            outcome = self.verdict_report_outcome(state, name, b.last)
            if outcome is None:
                plan.append(_settlement(name, b.last, "failed", REPORT_CHANGED, None, kind="outcome"))
            else:
                plan.append(_settlement(name, b.last, "valid", "report-present", outcome[0], kind="outcome"))
        for _ in open_oneoffs(state.events, state.seq):
            plan.append(_settlement(ONEOFF_BRANCH, 0, None, ONEOFF_ABANDONED, None, kind="oneoff"))
        return plan

    def outcome_missing(self, state, branch: str, attempt: int) -> bool:
        """Whether `attempt` of `branch` has a worker's valid verdict (one that names the report it checked) at this
        step visit and no `report-outcome` after it. An ask, script or settled branch's verdict never has one."""
        verdict = state.branches[branch].verdicts.get(attempt)
        return (
            verdict is not None
            and verdict["data"]["verdict"] == "valid"
            and verdict["data"].get("reportsha") is not None
            and not any(
                _kind(e) == "report-outcome"
                and e["seq"] == state.seq
                and (e["branch"], e["attempt"]) == (branch, attempt)
                for e in state.events
            )
        )

    def verdict_report_outcome(self, state, branch: str, attempt: int) -> tuple[str, dict] | None:
        """The outcome of the report a valid verdict named, or None when the report on disk is no longer the one the
        verdict checked (its hash differs) or cannot be read."""
        verdict = state.branches[branch].verdicts[attempt]["data"]
        try:
            outcome, data = self.report_outcome(state, branch, attempt)
        except REPORT_UNREADABLE:
            return None
        if data["reportsha"] != verdict.get("reportsha"):
            return None
        return outcome, data

    def record_settlements(self, plan: list[dict]) -> list[dict]:
        """Record each planned verdict through `run_dir.py check --context resume`, which judges the attempt as it is
        now. No run lock is held here: check takes the lock itself and the lock is not re-entrant. An attempt that
        already has a verdict, or was retried since the plan, is settled already and skipped. What comes back is what
        was recorded."""
        recorded = []
        for item in plan:
            if item["kind"] == "outcome":
                settled = self.record_missing_outcome(item["branch"], item["attempt"])
                if settled is not None:
                    recorded.append(settled)
                continue
            if item["kind"] == "oneoff":
                if self.close_abandoned_oneoff():
                    recorded.append(item)
                continue
            args = ("--branch", item["branch"], "--attempt", str(item["attempt"]), "--context", "resume")
            try:
                fields = self.rd("check", *args)
            except EngineRefusal as refused:
                if refused.code in ALREADY_SETTLED:
                    continue
                raise
            verdict, reason, outcome = fields["verdict"], fields["reason"], None
            if verdict == "valid":
                outcome = self.record_outcome(item["branch"], item["attempt"])
                if outcome is None:
                    verdict, reason = "failed", REPORT_CHANGED
            recorded.append(_settlement(item["branch"], item["attempt"], verdict, reason, outcome))
        return recorded

    def record_outcome(self, branch: str, attempt: int, *, settle_changed: bool = True) -> str | None:
        """Write the `report-outcome` of a valid attempt, once: the run lock is taken, the log read again inside it and
        an outcome already recorded for the attempt is left alone. Returns the outcome. A report that no longer
        matches the verdict's `reportsha` records no outcome: with `settle_changed` the attempt is made `failed` with
        the reason `report-changed` (see `fail_report_changed`) and None is returned, so a caller settling several
        things carries on with the rest; without it (`returned`) the call is refused `report-changed` and nothing is
        written."""
        with self.run_locked():
            state = self.read()
            self.refuse_closed(state)
            already = [
                e
                for e in state.events
                if _kind(e) == "report-outcome"
                and e["seq"] == state.seq
                and (e["branch"], e["attempt"]) == (branch, attempt)
            ]
            if already:
                return already[-1]["data"]["outcome"]
            found = self.verdict_report_outcome(state, branch, attempt)
            if found is None:
                if not settle_changed:
                    raise self.report_changed_refusal(branch, attempt)
                if self.outcome_missing(state, branch, attempt):
                    self.fail_report_changed(state, branch, attempt)
                return None
            self.emit_locked("report-outcome", found[1], state, branch=branch, attempt=attempt)
            return found[0]

    def fail_report_changed(self, state, branch: str, attempt: int) -> None:
        """Make a valid attempt whose report changed after its check `failed` by a second verdict for it (the latest
        verdict of an attempt is the one that counts), so `next` retries the step. The run lock is held."""
        self.emit_locked(
            "attempt-verdict", {"verdict": "failed", "reason": REPORT_CHANGED}, state, branch=branch, attempt=attempt
        )

    def record_missing_outcome(self, branch: str, attempt: int) -> dict | None:
        """Settle a valid verdict that lacks its `report-outcome`, once: under the run lock, on the log read inside
        it. The report the verdict names gives its outcome; a report that no longer hashes to the verdict's
        `reportsha` (or cannot be read) makes the attempt `failed` with the reason `report-changed` by a second
        verdict, so the step retries. Nothing is written when the outcome is there already. Returns the settlement
        entry of what was written, else None."""
        with self.run_locked():
            state = self.read()
            self.refuse_closed(state)
            if branch not in state.branches or attempt not in state.branches[branch].verdicts:
                return None
            if not self.outcome_missing(state, branch, attempt):
                return None
            found = self.verdict_report_outcome(state, branch, attempt)
            if found is None:
                self.fail_report_changed(state, branch, attempt)
                return _settlement(branch, attempt, "failed", REPORT_CHANGED, None, kind="outcome")
            self.emit_locked("report-outcome", found[1], state, branch=branch, attempt=attempt)
            return _settlement(branch, attempt, "valid", "report-present", found[0], kind="outcome")

    def close_abandoned_oneoff(self) -> bool:
        """Close the oldest one-off still open with a `worker-finished` carrying the abandoned-worker marker, under
        the run lock and on the log read inside it. False when none is open any more."""
        with self.run_locked():
            state = self.read()
            self.refuse_closed(state)
            if not open_oneoffs(state.events, state.seq):
                return False
            self.emit_locked(
                "worker-finished",
                {"workerid": ONEOFF_ABANDONED_ID, "usage": {"unreadable": ONEOFF_ABANDONED}},
                state,
                branch=ONEOFF_BRANCH,
                attempt=0,
            )
            return True

    def ritual_steps_file(self, ritual: str) -> Path:
        if not RESUME_RITUAL_RE.fullmatch(ritual):
            raise EngineRefusal(
                "unsafe-value",
                f"ritual {ritual[:40]!r} is not a safe ritual name ({RESUME_RITUAL_RE.pattern})",
                "open the run again with a ritual named after a shipped skill",
            )
        path = self.scripts_dir.parent / "skills" / ritual / "steps.json"
        if not path.is_file():
            raise EngineRefusal(
                "steps-file-missing",
                f"the ritual {ritual} has no steps file: {path}",
                "resume a run of a shipped ritual",
            )
        return path

    def cmd_decide(self) -> int:
        state = self.read()
        self.emit("decision", {"option": self.a.option, "basis": self.a.basis}, state, branch="run", attempt=0)
        return self.say({"run": self.runid, "decided": self.a.option, "basis": self.a.basis})

    def cmd_oneoff(self) -> int:
        role = self.a.role
        if not AGENT_RE.fullmatch(role):
            raise EngineRefusal("usage", f"--role {role[:40]!r} is not a plain agent name")
        try:
            starts_agents = steps.agent_can_start_agent(self.agents_dir / f"{role}.md")
        except steps.AgentDefinitionError as exc:
            raise EngineRefusal(exc.code, exc.message, "pass the name of a craft agent") from None
        if starts_agents:
            raise EngineRefusal(
                "agent-can-start-agent", f"agent {role!r} can start another agent", "pass a role that cannot"
            )
        tools = steps.agent_tools(self.agents_dir / f"{role}.md")
        held = [t for t in tools if steps.tool_name(t) not in ONEOFF_ALLOWED_TOOLS]
        if held:
            raise EngineRefusal(
                "oneoff-role-not-read-only",
                f"agent {role!r} holds {', '.join(held)}, and a one-off may hold only Read, Grep and Glob",
                "pass a role whose tools line grants only Read, Grep and Glob",
            )
        if role != worker_guard.ONEOFF_ROLE:
            raise EngineRefusal(
                "oneoff-role-not-oneoff-worker",
                f"agent {role!r} is not oneoff-worker, and the worker guard confines only oneoff-worker",
                "pass --role oneoff-worker, or omit --role",
            )
        state = self.read()
        if state.closed:
            raise EngineRefusal("run-closed", "the run is closed", "open a new run")
        raw = self.read_file(self.a.file)
        kind, model = "ordinary", DEFAULT_MODEL
        dispatch = self.dispatch(role, "ordinary", DEFAULT_MODEL)
        if not isinstance(dispatch, dict) or dispatch.get("kind") != "ordinary":
            parked = _park("dispatch-refused", state.step, role=role)
            return self.say({"run": self.runid, **parked, "message": describe(parked)})
        with self.run_locked():
            state = self.read()
            self.refuse_closed(state)
            if open_oneoffs(state.events, state.seq):
                raise EngineRefusal(
                    "oneoff-already-open",
                    "a one-off worker is already open at this step",
                    "wait for it to finish and run returned --branch oneoff for it, then start the next",
                )
            rel = self.store("oneoff", f"{state.seq:04d}-brief", raw)
            self.store(
                "oneoff", f"{state.seq:04d}-denials-mark", str(worker_guard.denials_size(self.root)).encode()
            )
            data = {"role": role, "wkind": kind, **({"model": model} if model else {})}
            self.emit_locked(
                "worker-started", data, state, branch=ONEOFF_BRANCH, attempt=0, step=state.step or "oneoff"
            )
        return self.say(
            {
                "run": self.runid,
                "action": "worker",
                "step": state.step or "oneoff",
                "agent": role,
                "model": model,
                "kind": kind,
                "dispatch": dispatch,
                "procedure": [str(self.agents_dir / f"{role}.md")],
                "inputs": {"run_dir": str(self.root), "brief": str(self.root / rel)},
            }
        )


RESUME_RITUAL_RE = run_dir.STEP_RE


def resume_output(
    action: str,
    *,
    confirmed: bool,
    run: str | None = None,
    runs: list[dict] | None = None,
    since_seconds: int | None = None,
    steps_file: str | None = None,
    standing: list[str] | None = None,
    settlements: list[dict] | None = None,
    then: str,
    message: str,
) -> dict:
    """The one object `resume` prints, always with these keys in this order. `settlements` are {kind, branch, attempt,
    verdict, reason, outcome} with the fields that do not apply None; `standing` is at most five plain lines."""
    return {
        "action": action,
        "run": run,
        "confirmed": confirmed,
        "runs": runs or [],
        "since_seconds": since_seconds,
        "steps_file": steps_file,
        "standing": standing or [],
        "settlements": settlements or [],
        "then": then,
        "message": message,
    }


def _settlement(
    branch: str, attempt: int, verdict: str | None, reason: str, outcome: str | None, *, kind: str = "verdict"
) -> dict:
    """One entry of resume's `settlements`: the verdict recorded (or to record) for an attempt, with the outcome of
    its report when the verdict is valid; `kind` `outcome` is the outcome a valid verdict lacked (or, with the verdict
    `failed` and the reason `report-changed`, the failure recorded because the report no longer matches the
    verdict), `oneoff` the close of a one-off that never returned (no verdict)."""
    return {
        "kind": kind,
        "branch": branch,
        "attempt": attempt,
        "verdict": verdict,
        "reason": reason,
        "outcome": outcome,
    }


def planned_events(state, settlements: list[dict], details: dict | None = None) -> list[dict]:
    """The events recording `settlements` would add to the log, in memory and never written, built on the run's
    last event so `next_action` can read them: a verdict, carrying the file check's `detail` the park rules read when
    `details` has one for its branch and attempt, and for a valid one the outcome of its report."""
    template = state.events[-1]
    added = []

    def add(kind: str, data: dict, branch: str, attempt: int) -> None:
        added.append(
            {
                **template,
                "type": f"{events.TYPE_PREFIX}{kind}.v{events.VERSION}",
                "step": state.step,
                "seq": state.seq,
                "branch": branch,
                "attempt": attempt,
                "data": data,
            }
        )

    for s in settlements:
        if s["kind"] == "oneoff" or (s["reason"] == REPORT_CHANGED and s["verdict"] == "valid"):
            continue
        if s["kind"] == "verdict" or s["verdict"] == "failed":
            data = {"verdict": s["verdict"], "reason": s["reason"]}
            detail = (details or {}).get((s["branch"], s["attempt"]))
            if detail is not None and s["verdict"] == "failed":
                data["detail"] = detail
            add("attempt-verdict", data, s["branch"], s["attempt"])
        if s["outcome"]:
            add("report-outcome", {"outcome": s["outcome"]}, s["branch"], s["attempt"])
    return added


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _say_to_confirm(settlements: list[dict]) -> str:
    verdicts = sum(s["kind"] == "verdict" or s["verdict"] == "failed" for s in settlements)
    outcomes = sum(bool(s["outcome"]) for s in settlements)
    oneoffs = sum(s["kind"] == "oneoff" for s in settlements)
    text = f"{_count(verdicts, 'verdict')} and {_count(outcomes, 'outcome')}"
    if oneoffs:
        text += f" and {_count(oneoffs, 'one-off worker')} to close"
    return f"{text} are still to be confirmed: run resume --confirm to record them."


def _why_retried(history: list[dict], seq, branch: str, attempt: int) -> str:
    """How the attempt before `attempt` of `branch` ended at step visit `seq`: cut off, or failed with its reason."""
    verdict = [
        e["data"]
        for e in history
        if _kind(e) == "attempt-verdict" and (e["seq"], e["branch"], e["attempt"]) == (seq, branch, attempt - 1)
    ][-1]
    return "was cut off" if verdict["verdict"] == "interrupted" else f"failed ({verdict['reason']})"


def _say_worker_entry(entry: dict, history: list[dict], seq) -> str:
    phase = entry["phase"]
    if phase == "retry":
        return f"{_why_retried(history, seq, entry['branch'], entry['attempt'])}, so it will be retried"
    if phase == "resume":
        return "has not reported"
    return "is to be started"


def _say_action(action: dict, history: list[dict], sf: dict, state) -> str:
    """The line that says what the run waits on or what comes next, from the action `next_action` names."""
    kind, phase, step = action["action"], action["phase"], action.get("step")
    kind_of_step = sf["steps"][step]["kind"] if step in sf["steps"] else None
    if kind == "park":
        reason = action["reason"] + (f" ({action['reason_code']})" if action.get("reason_code") else "")
        return f"The run is parked at step {step}: {reason}."
    if phase == "begin":
        lead = f"Moving on to step {step}" if state.step else f"Starting at step {step}"
        what = {
            "worker": "a worker will be started",
            "ask": "the operator will be asked",
            "script": "its script will be run",
        }.get(kind_of_step, "the ritual ends")
        return f"{lead}, where {what}."
    if kind == "advised":
        return f"The stop advisor answered step {step}; its answer is to be recorded."
    if kind == "worker" and action.get("branch") == ADVISOR_BRANCH:
        return f"The stop advisor is to answer step {step} (attempt {action['attempt']})."
    if kind == "ask":
        if phase in ("waiting", "advised"):
            form = sf["steps"][step]["form"]
            said = (
                f"Questions are waiting on the operator at step {step}"
                if form == "questions"
                else f"Waiting on the operator to answer step {step}"
            )
            if phase == "advised":
                said += f": the stop advisor handed it over ({action['advisor']})"
            return said + "."
        return f"Step {step} is about to ask the operator."
    if kind == "script-run":
        return f"Step {step} is about to run its script."
    if kind == "end":
        return f"The run is at its end step {step}."
    if kind == "adopt":
        return f"Step {step} would adopt slice parent {action['parent']}: the create step runs next and adopts it."
    entries = action["branches"] if kind == "workers" else [action | {"branch": WORKER_BRANCH}]
    if kind == "worker":
        entry = entries[0]
        if entry["phase"] == "dispatch":
            return f"A worker is to be started for step {step} (attempt {entry['attempt']})."
        return f"A worker was started for step {step} and {_say_worker_entry(entry, history, action['seq'])}."
    parts = [f"{e['branch']} {_say_worker_entry(e, history, action['seq'])}" for e in entries]
    return f"Workers were started for step {step}: " + "; ".join(parts) + "."


def _say_call(call: dict) -> str:
    """One line of the run's call log as the end report shows it."""
    taken = "decided" if call["decided"] else "escalated"
    return (
        f"{call['stop']}: {call['call']} (rested on: {call['rested_on']}; odds {call['odds']:g}; "
        f"{call['cost']}; {taken})"
    )


FINDING_GROUPS = (("fixed", "Fixed"), ("accepted", "Accepted"), ("dropped", "Dropped"))
ANSWER_IN_WORDS = (
    "Answer in your own words: say yes, ask why about one of the reasons, or say what is wrong with one (stale, does "
    "not apply, something missing). The advisor turns your words into the stop's answer, or works its proposal out "
    "again.\n"
)


def _say_findings(findings: list[dict]) -> str:
    if not findings:
        return ""
    out = "\n## What the advisor did about each finding\n"
    for did, heading in FINDING_GROUPS:
        group = [f for f in findings if f["did"] == did]
        if group:
            out += f"\n### {heading}\n\n" + "".join(f"- {f['finding']}: {f['why']}\n" for f in group)
    return out


def _say_escalation(doc: dict) -> str:
    records = ", ".join(doc["records"]) or "none found"
    reasons = "".join(f"{n}. {r['claim']} (rests on: {r['rests_on']})\n" for n, r in enumerate(doc["reasons"], 1))
    alternatives = "".join(f"\n  - {a['option']} (cost: {a['cost']})" for a in doc["alternatives"])
    return (
        "## The stop advisor needs you\n\n"
        f"I think we should {doc['proposal']}, because:\n\n{reasons}\n"
        f"- What it needs from you: {NEEDS_SAID[doc['needs']]}\n"
        f"- Why it could not settle this itself: {doc['why_not_self']}\n"
        f"- How to answer: {REPLY_MODE_SAID[doc['reply_mode']]}\n"
        f"- The alternatives:{alternatives}\n"
        f"- Records its search found: {records}\n"
        f"- What left it unsure: {doc['unsure']}\n"
        f"{_say_findings(doc['findings'])}\n"
        + ANSWER_IN_WORDS
    )


def _say_followup(doc: dict) -> str:
    explanation = f"{doc['explanation']}\n\n" if doc["explanation"].strip() else ""
    return f"## The stop advisor answers and asks\n\n{explanation}{doc['question']}\n\n" + ANSWER_IN_WORDS


def _say_settlements(settlements: list[dict]) -> str:
    return "; ".join(
        (
            f"one-off closed ({s['reason']})"
            if s["kind"] == "oneoff"
            else f"{s['branch']} attempt {s['attempt']} {s['verdict']} ({s['reason']})"
        )
        + (f", outcome {s['outcome']}" if s["outcome"] else "")
        for s in settlements
    )


def open_oneoffs(events_: list[dict], seq: int) -> list[dict]:
    """The one-offs of a log still open at step visit `seq`: their `worker-started` events, oldest first, beyond
    the count of `worker-finished` events on the oneoff branch there."""
    here = [e for e in events_ if e["seq"] == seq and e["branch"] == ONEOFF_BRANCH]
    started = [e for e in here if _kind(e) == "worker-started"]
    return started[sum(_kind(e) == "worker-finished" for e in here) :]


def _mark_number(path: Path) -> int:
    return int(path.stem.rsplit("-", 1)[1])


def _adopt_message(action: dict) -> str:
    return (
        f"{action['disagreement']}. No record changed. Use slice parent {action['parent']} instead of creating "
        "another"
        + (" (the create step runs next and adopts it)." if action.get("created_here") else ", then run next.")
    )


def _last_json_line(text: str):
    for line in reversed((text or "").splitlines()):
        if line.strip():
            try:
                return json.loads(line)
            except ValueError:
                return None
    return None


def _unsafe_name_key(vault: Path, rel: str, line: int) -> str | None:
    try:
        obj = json.loads((vault / rel).read_text(encoding="utf-8", errors="replace").split("\n")[line - 1])
    except (OSError, ValueError, RecursionError, IndexError):
        return None
    if not isinstance(obj, dict):
        return None
    for key, pattern in (
        ("task", events.NAME_RE),
        ("spec", events.NAME_RE),
        ("step", events.NAME_RE),
        ("branch", events.BRANCH_RE),
    ):
        value = obj.get(key)
        if value is not None and not (isinstance(value, str) and pattern.fullmatch(value)):
            return key
    return None


class QuestionsInvalid(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _write_file(path: Path, content: bytes, sync: bool = False) -> None:
    unwritable = QuestionsInvalid("ask-file-unwritable")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError:
        raise unwritable from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise unwritable
        with os.fdopen(fd, "wb", closefd=False) as f:
            f.write(content)
            if sync:
                f.flush()
                os.fsync(f.fileno())
    except OSError:
        raise unwritable from None
    finally:
        os.close(fd)


UNSAFE_CATEGORIES = ("Cc", "Cf", "Zl", "Zp")


def _text_problem(value, empty: str, too_long: str, control: str, limit: int) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return empty
    if len(value) > limit:
        return too_long
    if any(unicodedata.category(c) in UNSAFE_CATEGORIES for c in value):
        return control
    return None


def validate_questions(stdout: str) -> tuple[str, list[dict]]:
    """The message and questions of a questions-form render's stdout; raises QuestionsInvalid(code) naming the
    first broken rule, never the content."""
    try:
        doc = json.loads(stdout)
    except (ValueError, RecursionError):
        raise QuestionsInvalid("questions-not-json") from None
    if not isinstance(doc, dict):
        raise QuestionsInvalid("questions-not-json")
    if set(doc) != {"message", "questions"}:
        raise QuestionsInvalid("questions-keys")
    message, questions = doc["message"], doc["questions"]
    if not isinstance(message, str) or not message.strip():
        raise QuestionsInvalid("questions-message-empty")
    if any(
        unicodedata.category(c) in UNSAFE_CATEGORIES and c not in "\n\t" for c in message
    ):
        raise QuestionsInvalid("questions-message-control")
    if not isinstance(questions, list) or not questions:
        raise QuestionsInvalid("questions-empty")
    if len(questions) > QUESTIONS_MAX:
        raise QuestionsInvalid("questions-too-many")
    ids: set[str] = set()
    for q in questions:
        if not isinstance(q, dict) or set(q) != {"id", "question", "options"}:
            raise QuestionsInvalid("question-keys")
        qid = q["id"]
        if not isinstance(qid, str) or any(unicodedata.category(c) in UNSAFE_CATEGORIES for c in qid):
            raise QuestionsInvalid("id-control" if isinstance(qid, str) else "id-bad")
        if not events.NAME_RE.fullmatch(qid):
            raise QuestionsInvalid("id-bad")
        if qid in ids:
            raise QuestionsInvalid("id-duplicate")
        ids.add(qid)
        problem = _text_problem(
            q["question"], "question-empty", "question-too-long", "question-control", QUESTION_MAX_CHARS
        )
        if problem:
            raise QuestionsInvalid(problem)
        options = q["options"]
        if not isinstance(options, list) or len(options) < OPTIONS_MIN:
            raise QuestionsInvalid("options-too-few")
        if len(options) > OPTIONS_MAX:
            raise QuestionsInvalid("options-too-many")
        seen: set[str] = set()
        for option in options:
            problem = _text_problem(option, "option-empty", "option-too-long", "option-control", OPTION_MAX_CHARS)
            if problem:
                raise QuestionsInvalid(problem)
            if option != option.strip():
                raise QuestionsInvalid("option-whitespace")
            norm = unicodedata.normalize("NFC", option)
            if norm in seen:
                raise QuestionsInvalid("option-duplicate")
            seen.add(norm)
    try:
        message.encode("utf-8")
        for q in questions:
            q["question"].encode("utf-8")
            for option in q["options"]:
                option.encode("utf-8")
    except UnicodeEncodeError:
        raise QuestionsInvalid("text-unencodable") from None
    return message, questions


def validate_answers(raw: bytes, questions: list[dict]) -> None:
    """Refuses with the first broken rule of a reply to `questions`, naming the question id and, for a choice
    that is not offered, the options; the engine checks shape and membership only."""
    class Repeats(dict):
        key = ""

    def pairs(items):
        seen: set[str] = set()
        out = Repeats()
        for key, value in items:
            if key in seen and not out.key:
                out.key = key
            seen.add(key)
            out[key] = value
        return out

    fix = "write one JSON object keyed by question id, each value {\"choice\": an option or null, \"words\": text}"
    try:
        reply = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
    except (ValueError, RecursionError):
        raise EngineRefusal("answers-malformed", "the reply is not a JSON object", fix) from None
    if not isinstance(reply, dict):
        raise EngineRefusal("answers-malformed", "the reply is not a JSON object", fix)
    if reply.key:
        raise EngineRefusal("answers-malformed", f"the reply answers {reply.key[:40]!r} more than once", fix)
    for qid, entry in reply.items():
        if isinstance(entry, Repeats) and entry.key:
            raise EngineRefusal(
                "answers-malformed", f"the answer to question {qid[:40]!r} repeats the field {entry.key[:40]!r}", fix
            )
    by_id = {q["id"]: q for q in questions}
    for qid in reply:
        if qid not in by_id:
            raise EngineRefusal(
                "answers-unknown-question",
                f"the reply answers {qid[:40]!r}, which was not asked",
                f"answer only: {' '.join(by_id)}",
            )
    for qid in by_id:
        if qid not in reply:
            raise EngineRefusal("answers-missing-question", f"the reply has no answer for question {qid}", f"add {qid}")
    for qid, q in by_id.items():
        entry = reply[qid]
        if (
            not isinstance(entry, dict)
            or set(entry) != {"choice", "words"}
            or not isinstance(entry["words"], str)
            or not (entry["choice"] is None or isinstance(entry["choice"], str))
        ):
            raise EngineRefusal(
                "answers-malformed",
                f"the answer to question {qid} is not {{\"choice\": an option or null, \"words\": text}}",
                fix,
            )
        if entry["choice"] is not None and entry["choice"] not in q["options"]:
            raise EngineRefusal(
                "answers-not-an-option",
                f"the choice for question {qid} is not one of its options: {' | '.join(q['options'])}",
                f"choose one of the options of {qid}, or null with words",
            )
        if entry["choice"] is None and not entry["words"].strip():
            raise EngineRefusal(
                "answers-empty", f"question {qid} has no choice and no words", "choose an option or say it in words"
            )


def read_questions(step_dir: Path, expected_sha: str | None) -> list[dict]:
    """The questions a step directory holds, checked against the `ask` event's `questionssha`; refuses
    `questions-changed` when the file is missing, unreadable, not the hashed bytes or no longer questions."""
    changed = EngineRefusal(
        "questions-changed",
        "the questions file no longer matches the ask event's hash",
        "restore the step directory or close the run with `run_dir.py close --outcome abandoned`",
    )
    try:
        fd = os.open(step_dir / QUESTIONS_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            raw = f.read(MAX_INPUT_BYTES + 1)
        questions = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        raise changed from None
    if len(raw) > MAX_INPUT_BYTES:
        raise changed
    if expected_sha is None or events.short_hash(raw) != expected_sha or not isinstance(questions, list):
        raise changed
    return questions


def render_ask(step: dict, state, root: Path, steps_file: str | None) -> str:
    """The operator's message at an ask step: the decision the last worker reported, if any, then how to answer."""
    lines = [f"# Decision needed at step {step['name']}", ""]
    reported = [e for e in state.events if _kind(e) == "report-outcome" and "reportpath" in e["data"]]
    decision = None
    if reported:
        try:
            decision = json.loads((root / reported[-1]["data"]["reportpath"]).read_text(encoding="utf-8")).get(
                "decision"
            )
        except (OSError, ValueError, AttributeError):
            decision = None
    if isinstance(decision, dict):
        lines += [str(decision.get("question", "")), ""]
        for n, option in enumerate(decision.get("options", [])):
            lines.append(f"{n}. {option}")
        lines += ["", f"Recommended: {decision.get('recommendation')}", ""]
    lines.append("Answers this step accepts: " + ", ".join(step["outcomes"]) + ".")
    lines.append("")
    lines.append("Write the operator's words to a file, then run:")
    lines.append(
        f"    run_engine.py answer --steps {steps_file or '<step file>'} --kind {'|'.join(answer_kinds(step))} "
        "--file <file> [--outcome <answer>]"
    )
    lines.append("The answer kind names the outcome unless --outcome says which one it is.")
    return "\n".join(lines) + "\n"


# -- entry ------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("next", "returned", "answer", "words", "decide", "oneoff", "resume"):
        s = sub.add_parser(name, exit_on_error=False)
        s.add_argument("--repo", default=".")
        s.add_argument("--vault")
        s.add_argument("--run")
        if name == "resume":
            s.add_argument("--confirm", action="store_true")
        else:
            s.add_argument("--steps")
        if name == "next":
            s.add_argument("--task")
        if name == "returned":
            s.add_argument("--branch", required=True)
            s.add_argument("--attempt", type=int)
            s.add_argument("--worker-id", required=True)
        if name == "answer":
            s.add_argument("--kind", required=True, choices=ANSWER_KINDS)
            s.add_argument("--file", required=True)
            s.add_argument("--outcome")
        if name == "decide":
            s.add_argument("--option", required=True, type=int)
            s.add_argument("--basis", required=True, choices=DECISION_BASES)
        if name in ("oneoff", "words"):
            s.add_argument("--file", required=True)
        if name == "oneoff":
            s.add_argument("--role", default=DEFAULT_ONEOFF_ROLE)
    return p


def main(
    argv=None,
    *,
    seams=None,
    harness_reader=steps.read_harness_names,
    agents_dir=steps.DEFAULT_AGENTS_DIR,
    scripts_dir=SCRIPTS_DIR,
    git=run_dir._git,
    now=None,
    env=None,
    runner=None,
    hostname=None,
    token=None,
) -> int:
    try:
        try:
            a = _parser().parse_args(sys.argv[1:] if argv is None else argv)
        except SystemExit as stop:
            if stop.code == 0:
                return 0
            raise EngineRefusal("usage", "bad arguments", "run with --help to see the arguments") from None
        except argparse.ArgumentError:
            raise EngineRefusal("usage", "bad arguments", "run with --help to see the arguments") from None
        seams = seams or Seams(records=lambda spec, run_id=None: read_records(spec, runner, run_id))
        engine = Engine(
            a,
            seams=seams,
            harness_reader=harness_reader,
            agents_dir=agents_dir,
            scripts_dir=scripts_dir,
            git=git,
            now=now,
            env=os.environ if env is None else env,
            runner=runner,
            hostname=hostname,
            token=token,
        )
        return getattr(engine, f"cmd_{a.cmd}")()
    except EngineRefusal as r:
        _refuse(str(r), r.code, r.next_step)
    except run_dir.Refusal as r:
        _refuse(str(r), r.code, r.next_step)
    except events.EventRefused as r:
        _refuse(r.reason, r.code, "fix what the reason names; the command stopped and no step advanced")
    return 2


def _refuse(reason: str, code: str, next_step: str) -> None:
    print(f"{PROG}: reason: {reason}", file=sys.stderr)
    print(f"{PROG}: reason-code: {code}", file=sys.stderr)
    print(f"{PROG}: next: {next_step}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
