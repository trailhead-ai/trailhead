#!/usr/bin/env python3
"""Plan steps: the one script every script step of the plan step file names.

    plan_steps.py --repo R --run RUNID --step prepare --spec PARENT [--vault V]

The run engine runs a script step as `python <script> --repo R --run RUNID --step STEPNAME --spec SPEC [--vault V]`
and reads the `{"outcome": O}` JSON line that ends the script's stdout. A plan run is keyed on the slice parent's
task name, which the engine hands over in the `--spec` slot, so `SPEC` is that name (bare or `task/<name>`) and
must be the one the run was opened for. This adapter maps the call onto the plan scripts, which keep their own
command lines, and prints the outcome line. `--vault` is the vault root the run's events live in; it is used to
find the run and is never passed on.

    prepare   runs plan_prepare.py over the run directory (`--dir`). Outcomes: design, stop, pending, refused. On the
              design route it writes only the prior-art scout's inputs.
    gather    runs plan_prepare.py with `--gather`, after the scout: writes the designer's inputs file
              (`plan-inputs.json`). Outcomes: gathered, refused.

    write     runs plan_write.py over the plan the latest accepted design attempt wrote (found through the run's log,
              never a path a worker names). Outcomes: written, stale, refused. Writes `write-result.json`.

OUTCOMES names, per step, every outcome the adapter can print; the step file must route each of them. A step
that gains an outcome or a script is added to OUTCOMES, and the shipped step file's routing test reads it.

The script's own stdout is kept in the run directory as JSON (`prepare-result.json`: `{step, outcome, fields}`,
every `key: value` line of the output grouped by key) so a later step can say what happened without running
anything again. An outcome the step does not list, or a script that exits non-zero, is a failed step: stderr gets
`plan_steps.py: reason-code: <code>` and the exit is 2.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import found_work  # noqa: E402
import plan_prepare  # noqa: E402
import plan_write  # noqa: E402
import run_dir  # noqa: E402
import slice_steps  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

PROG = "plan_steps.py"
OUTCOMES = {
    "prepare": ("design", "stop", "pending", "refused"),
    "gather": ("gathered", "refused"),
    "write": ("written", "stale", "refused"),
}
RESULT_FILES = {"prepare": "prepare-result.json", "gather": "gather-result.json", "write": "write-result.json"}
DESIGN_STEP = "design"
PLAN_FILE = "plan.json"


def _prepare(run: slice_steps.Run, repo: str, runner, env, step: str) -> str:
    argv = ["--parent", run.spec, "--dir", str(run.root), "--repo", repo]
    if step == "gather":
        argv.append("--gather")
    code, out, _ = slice_steps._call(plan_prepare.main, argv, runner=runner, env=env)
    if code != 0:
        raise StepFailed("script-failed", f"plan_prepare.py could not run (exit {code})")
    first = out.splitlines()[0] if out.strip() else ""
    outcome = first.removeprefix("outcome: ") if first.startswith("outcome: ") else ""
    if outcome not in OUTCOMES[step]:
        raise StepFailed("outcome-not-routed", f"plan_prepare.py said {outcome[:40]!r}, which this step does not route")
    if step == "gather" and outcome == "gathered":
        plan_write.snapshot_parent(runner, run.spec, run.root)
    _store(run, step, outcome, slice_steps._fields(out))
    return outcome


def _store(run: slice_steps.Run, step: str, outcome: str, fields: dict) -> None:
    sp.write_json_atomically(str(run.root / RESULT_FILES[step]), {"step": step, "outcome": outcome, "fields": fields})


def _write(run: slice_steps.Run, repo: str, runner, step: str) -> str:
    attempt = slice_steps.latest_attempt(run, DESIGN_STEP)
    if attempt is None:
        raise StepFailed("no-design-attempt", "the run holds no accepted design attempt")
    argv = ["--parent", run.spec, "--plan", str(attempt[0] / PLAN_FILE), "--dir", str(run.root), "--run", run.runid,
            "--repo", repo]
    outcome, fields = slice_steps._run_script(plan_write.main, argv, OUTCOMES[step], runner, "plan_write.py")
    _store(run, step, outcome, fields)
    return outcome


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


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = slice_steps.open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner,
                                   hostname=hostname)
        if run.spec != a.spec.removeprefix("task/"):
            raise StepFailed("spec-mismatch", "the run was opened for a different parent")
        try:
            outcome = (_write(run, a.repo, runner, a.step) if a.step == "write"
                       else _prepare(run, a.repo, runner, env, a.step))
        except Refusal as r:
            raise StepFailed(r.reason_code, "a plan script refused") from None
    except StepFailed as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: {failed.code}", file=sys.stderr)
        return 2
    print(f"{a.step}: {outcome}")
    print(json.dumps({"outcome": outcome}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
