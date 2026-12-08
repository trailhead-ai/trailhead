#!/usr/bin/env python3
"""Execute claim: the check execute runs on a slice parent before it claims it.

    execute_claim.py --parent P

`P` is the task name execute was pointed at, bare or `task/<name>`. The outcome is the first stdout line,
`outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr `execute_claim.py: reason-code: ...`) is
a script that could not run. Nothing is written.

    clear     the record carries neither plan mark, so execute may go on to claim it. A standalone task has none.
    refused   one `reason-code:` line for each mark that stands, then a `remedy:` line naming /craft:plan:
                plan-awaiting-approval   the parent carries `craft/plan-awaiting-approval`: the plan was written but
                                         the operator has not approved it.
                plan-council-pending     the parent carries `craft/plan-council-pending`: the plan changed since the
                                         council last reviewed it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followup_gather as gather  # noqa: E402
import plan_prepare  # noqa: E402
import plan_write  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "execute_claim.py"
MARKS = (
    (plan_prepare.AWAITING_LABEL, "plan-awaiting-approval"),
    (plan_prepare.PENDING_LABEL, "plan-council-pending"),
)
REMEDY = "run /craft:plan on this parent to finish the review and approve the plan, then run execute again"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def run(runner, parent: str) -> tuple[str, list[str]]:
    name = parent.removeprefix("task/")
    sw.check_names(name)
    labels = gather._labels(plan_write._read_parent(runner, name).sidecar)
    codes = [code for label, code in MARKS if label in labels]
    if not codes:
        return "clear", [f"parent: task/{name}"]
    return "refused", [f"reason-code: {c}" for c in codes] + [f"remedy: {REMEDY}"]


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
