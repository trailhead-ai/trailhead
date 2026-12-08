#!/usr/bin/env python3
"""Plan approve: the plan step file's `approve` script step. It lets a plan go on to execute only when nothing is
left to settle, and then clears the parent's `craft/plan-awaiting-approval` label.

    plan_approve.py --parent P

`P` is the slice parent's task name, bare or `task/<name>`. The outcome is the first stdout line,
`outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr `plan_approve.py: reason-code: ...`) is
a script that could not run or a write that failed.

    approved  `parent: task/<name>` and `continue: execute`. The only record change is that the label
              `craft/plan-awaiting-approval` is removed; every other label and the body are left as they were.
    refused   nothing written. One `reason-code:` line for every blocker that holds, each with the ids it names,
              then a `remedy:` line:
                council-pending               the parent carries `craft/plan-council-pending`.
                council-not-recorded          the parent's body holds no `## Council Review` pass and the pending mark
                                              that would say so is gone: a plan nobody reviewed is not approved.
                critical-without-disposition  `critical: C<n>, ...` the Criticals whose latest line has no
                                              disposition (any disposition, `resolved` included, settles one).
                question-unanswered           `question: Q<n>, ...` the parked questions with no answer.
                not-awaiting-approval         the parent does not carry `craft/plan-awaiting-approval`.

A parked question is answered when the parent's `## Plan` section holds an `**Answers:**` block with a line
`- Q<n>. <the operator's words>` for it. `read_answers` reads that block, and `blockers` is the one place the
rules above live: the stop reads it to list what blocks approval, so the list and the refusal always agree.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followup_gather as gather  # noqa: E402
import plan_council  # noqa: E402
import plan_prepare  # noqa: E402
import plan_write  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "plan_approve.py"
AWAITING_LABEL = plan_prepare.AWAITING_LABEL
PENDING_LABEL = plan_prepare.PENDING_LABEL
ANSWERS_LABEL = "Answers"
_ANSWER_LINE = re.compile(r"^- (Q[1-9][0-9]*)\. (.+)$")
_REMEDIES = {
    "council-pending": "run the council review again or revise the plan; either clears the mark",
    "council-not-recorded": "run the council review; approval needs at least one recorded pass",
    "critical-without-disposition": "reply to the stop with `C<n> accept|dispute: <reason>` for each one named",
    "question-unanswered": "answer each question named, then approve again",
    "not-awaiting-approval": "this plan is not waiting for approval; continue with execute or run plan again",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def read_answers(body: str) -> dict[str, str]:
    """{Q<n>: the operator's words} from the `**Answers:**` block of the body's `## Plan` section."""
    return plan_write.block_entries(body, ANSWERS_LABEL, _ANSWER_LINE)


def blockers(body: str, labels: dict) -> dict:
    """What stands between the plan and approval: `pending` (bool), `unreviewed` (bool: no council pass is
    recorded and the pending mark that already says so is gone), `critical` (ids of Criticals with no disposition) and
    `question` (ids of parked questions with no
    answer), the ids in order."""
    answered = read_answers(body)
    return {
        "pending": PENDING_LABEL in labels,
        "unreviewed": PENDING_LABEL not in labels and not plan_council.read_passes(body),
        "critical": [c["id"] for c in plan_council.read_criticals(body) if c["disposition"] is None],
        "question": [q["id"] for q in plan_write.read_plan_calls(body)[1] if q["id"] not in answered],
    }


def _refusal_lines(found: dict, labels: dict) -> list[str]:
    codes, lines = [], []
    if found["pending"]:
        codes.append("council-pending")
    if found["unreviewed"]:
        codes.append("council-not-recorded")
    if found["critical"]:
        codes.append("critical-without-disposition")
        lines.append("critical: " + ", ".join(found["critical"]))
    if found["question"]:
        codes.append("question-unanswered")
        lines.append("question: " + ", ".join(found["question"]))
    if AWAITING_LABEL not in labels:
        codes.append("not-awaiting-approval")
    out = [f"reason-code: {c}" for c in codes] + lines
    return out + ["remedy: " + "; ".join(_REMEDIES[c] for c in codes)]


def run(runner, parent: str) -> tuple[str, list[str]]:
    name = parent.removeprefix("task/")
    sw.check_names(name)
    read = plan_write._read_parent(runner, name)
    labels = gather._labels(read.sidecar)
    found = blockers(read.body, labels)
    if (
        found["pending"]
        or found["unreviewed"]
        or found["critical"]
        or found["question"]
        or AWAITING_LABEL not in labels
    ):
        return "refused", _refusal_lines(found, labels)
    plan_write.write_label(runner, read.vault, f"task/{name}", AWAITING_LABEL, None)
    return "approved", [f"parent: task/{name}", "continue: execute"]


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
        ap.add_argument("--parent", required=True)
        args = ap.parse_args(argv)
        outcome, lines = run(runner, args.parent)
    except Refusal as r:
        return emit_refusal(PROG, r)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome}")
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
