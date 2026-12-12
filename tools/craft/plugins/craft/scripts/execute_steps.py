#!/usr/bin/env python3
"""Execute steps: the one script every script step of the execute step file names.

    execute_steps.py --repo R --run RUNID --step entry --spec PARENT [--vault V]

The run engine runs a script step as `python <script> --repo R --run RUNID --step STEPNAME --spec SPEC [--vault V]`
and reads the `{"outcome": O}` JSON line that ends the script's stdout. An execute run is keyed on the task name the
operator pointed execute at (a slice parent or a standalone task), which the engine hands over in the `--spec` slot,
so `SPEC` is that name (bare or `task/<name>`) and must be the one the run was opened for. `--vault` is the vault
root the run's events live in; it is used to find the run and is never passed on. Nothing here assumes the working
directory is a git work tree: a run is found through `--repo`, and the records through lore.

    entry     the attended entry checks, read-only. In order: the name's safe shape (before any lore call); the
              record resolves; the shape (sub-plan root, ambiguous parent edge, slice with no children, standalone
              task whose dependency is unfinished); then the claim and status stops (an earlier push failed, a plan
              still with /craft:plan, which execute_claim.py decides, blocked, done, dropped or superseded).
              Outcomes:
                refused     one `reason-code:` line and a `remedy:` line. Nothing is written.
                ready       a plan parent that may be claimed and built from its first unfinished task. Fields
                            `shape: plan`, `tasks: N`.
                resume      a parent or task an earlier execute claimed: in-progress, carrying a `craft/branch` label
                            that equals its name. Fields `shape`, `branch`, `tasks`, `done`, `remaining` (the
                            task records' own statuses, so no finished task is built again) and `end-phases`
                            (`present` or `absent`: whether the body already carries an `## End Phases` note).
                            No run log is needed: the records alone say where the build stands. A task a prior run
                            left `in-progress` counts as remaining, and its half-built tree is not judged here.
                standalone  a childless task with no `parent` edge that may be built as the one unit. Fields
                            `shape: standalone`, `status` (`open` still needs refining, `ready` is runnable).

REASON_CODES names every reason-code a refusal can carry; the step file routes the outcome, and a stop says the
reason. A script that could not run, or a run opened for another parent, is a failed step: stderr gets
`execute_steps.py: reason-code: <code>` and the exit is 2.

The script's own stdout is kept in the run directory as JSON (`entry-result.json`: `{step, outcome, fields}`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import execute_claim  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import plan_write  # noqa: E402
import slice_steps  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

PROG = "execute_steps.py"
OUTCOMES = {"entry": ("refused", "ready", "resume", "standalone")}
REASON_CODES = {
    "entry": (
        "invalid-argument", "record-unresolved", "sub-plan-root", "ambiguous-parent-edge", "slice-has-no-children",
        "dependency-unfinished", "push-failed", "plan-awaiting-approval", "plan-council-pending", "blocked",
        "already-built", "closed", "branch-label-mismatch",
    ),
}
RESULT_FILES = {"entry": "entry-result.json"}
BRANCH_LABEL = "craft/branch"
PUSH_LABEL = "craft/push"
SLICE_LABEL = "craft/slice-parent"
END_PHASES = re.compile(r"^## End Phases[ \t]*$", re.MULTILINE)
GRAPH_LINE = re.compile(r"^(\s*)(\S+) \[([a-z-]+)\]( \(runnable\))?")
REMEDIES = {
    "invalid-argument": "pass the name of one task record",
    "record-unresolved": "the record does not resolve; check the name",
    "sub-plan-root": "run execute on its top-level plan",
    "ambiguous-parent-edge": "fix the parent edge by hand, then run execute again",
    "slice-has-no-children": "plan it first with /craft:plan",
    "dependency-unfinished": "finish the task it depends on first",
    "push-failed": "settle the failed push by hand and clear the craft/push label",
    "blocked": "clear the block first",
    "already-built": "the slice is already built; the pull request step resumes it, not execute",
    "closed": "the record is already closed",
    "branch-label-mismatch": "the craft/branch label does not name this task; fix the label by hand",
}


def _parse(argv: list[str]):
    class _P(argparse.ArgumentParser):
        def error(self, message):
            raise StepFailed("usage", message)

    ap = _P(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--step", required=True, choices=tuple(OUTCOMES))
    ap.add_argument("--spec", required=True)
    ap.add_argument("--vault")
    return ap.parse_args(argv)


def _refused(code: str, remedy: str | None = None) -> tuple[str, dict]:
    return "refused", {"reason-code": [code], "remedy": [remedy or REMEDIES[code]]}


def _graph(runner, vault: str, name: str) -> list[tuple[int, str, str, bool]]:
    try:
        done = gather._call(runner, ["task", "graph", "--vault", vault, name])
    except gather.GatherError as err:
        raise StepFailed("lore-failed", f"lore could not render the task graph ({err})") from None
    if done.returncode != 0:
        raise StepFailed("lore-failed", "lore could not render the task graph")
    rows = []
    for line in done.stdout.splitlines():
        m = GRAPH_LINE.match(line)
        if m:
            rows.append((len(m.group(1)), m.group(2), m.group(3), bool(m.group(4))))
    if not rows or rows[0][1] != name:
        raise StepFailed("graph-unreadable", "the task graph does not start at the task")
    return rows


def _entry(runner, name: str) -> tuple[str, dict]:
    try:
        read = plan_write._read_parent(runner, name)
    except Refusal as r:
        if r.reason_code == "parent-not-found":
            return _refused("record-unresolved")
        raise StepFailed(r.reason_code, "the record could not be read") from None
    sidecar = read.sidecar
    labels = gather._labels(sidecar)
    status = sidecar.get("status")
    rows = _graph(runner, read.vault, name)
    root, below = rows[0], rows[1:]
    has_parent = bool(sidecar.get("parent"))
    branch = labels.get(BRANCH_LABEL)

    if has_parent and below:
        return _refused("sub-plan-root")
    if has_parent:
        return _refused("ambiguous-parent-edge")
    if not below and (SLICE_LABEL in labels or (status == "in-progress" and branch is None)):
        return _refused("slice-has-no-children")
    if not below and status == "ready" and not root[3]:
        return _refused("dependency-unfinished")

    if labels.get(PUSH_LABEL) == "failed":
        return _refused("push-failed")
    outcome, claim_lines = execute_claim.run(runner, name)
    if outcome == "refused":
        codes = [ln.removeprefix("reason-code: ") for ln in claim_lines if ln.startswith("reason-code: ")]
        remedy = next(ln.removeprefix("remedy: ") for ln in claim_lines if ln.startswith("remedy: "))
        return "refused", {"reason-code": codes, "remedy": [remedy]}
    if status == "blocked":
        return _refused("blocked")
    if status == "done":
        return _refused("already-built")
    if status in ("dropped", "superseded"):
        return _refused("closed")

    shape = "plan" if below else "standalone"
    tasks = len(below)
    if status == "in-progress" and branch is not None:
        if branch != name or not gather._shape_ok(branch):
            return _refused("branch-label-mismatch")
        done = sum(1 for row in below if row[2] == "done")
        return "resume", {
            "shape": [shape], "branch": [branch], "tasks": [str(tasks)], "done": [str(done)],
            "remaining": [str(tasks - done)],
            "end-phases": ["present" if END_PHASES.search(read.body) else "absent"],
        }
    if shape == "standalone":
        return "standalone", {"shape": [shape], "status": [str(status)]}
    return "ready", {"shape": [shape], "tasks": [str(tasks)]}


def _store(run: slice_steps.Run, step: str, outcome: str, fields: dict) -> None:
    sp.write_json_atomically(str(run.root / RESULT_FILES[step]), {"step": step, "outcome": outcome, "fields": fields})


def main(argv: list[str], *, runner=None, env=None, git=None, now=None, hostname=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    kwargs = {k: v for k, v in (("git", git), ("now", now), ("hostname", hostname)) if v is not None}
    try:
        a = _parse(argv)
        run = slice_steps.open_run(a.repo, a.run, a.vault, env=env, runner=runner, **kwargs)
        name = a.spec.removeprefix("task/")
        if not gather._shape_ok(name):
            outcome, fields = _refused("invalid-argument")
        elif run.spec != name:
            raise StepFailed("spec-mismatch", "the run was opened for a different parent")
        else:
            outcome, fields = _entry(runner, name)
        _store(run, a.step, outcome, fields)
    except StepFailed as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: {failed.code}", file=sys.stderr)
        return 2
    print(f"{a.step}: {outcome}")
    for key, values in fields.items():
        for value in values:
            print(f"{key}: {value}")
    print(json.dumps({"outcome": outcome}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
