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

    council   runs council_inputs.py: writes the reviewers' inputs file (`council-inputs.json`). The scope is `revision`
              when the apply step routed into this step (the council then reviews only the tasks the revision
              changed) and `full` otherwise (the first write, or the stop's `council` reply). Outcomes: inputs,
              refused (a stamp the maturity renderer refuses is one of them).
    collect   runs plan_council.py `collect` over the `findings.json` each reviewer branch's latest accepted attempt
              of the review step left (found through the run's log): writes the synthesizer's inputs. Outcomes:
              collected, refused.
    record    runs plan_council.py `record` over the latest accepted synthesize attempt's `council.json` and the same
              four findings files: appends the pass to the parent and clears its council-pending mark. Outcomes:
              recorded, stale, refused.

    approve   runs plan_approve.py: refuses while the council-pending mark stands, a Critical has no disposition or
              a parked question is unanswered; otherwise clears the awaiting-approval mark. Outcomes: approved,
              refused. A refusal goes back to the stop, which says why.
    dispose   runs plan_dispose.py over the words the operator's latest `reply` answer stored and the message of the
              stop they answered (both found through the log, each checked against the hash the log recorded):
              records every Critical disposition the reply holds in one write. Outcomes: disposed (nothing but
              `accept` and `dispute` lines: back to the stop), revise (the reply also asks for a revision: on to
              `mark`), refused, stale (both back to the stop).

    mark      runs plan_mark.py over the words the operator's latest `reply` answer stored (found through the log and
              hash-checked): marks the plan council-pending before anything else of a revision
              changes. Outcomes: marked, refused. Writes `mark-result.json`.
    apply     runs plan_apply.py over the `plan.json` and `revision.json` the latest accepted revise attempt left
              and the same words: compares the plan the records hold with the revised plan itself. Outcomes: reshaped
              (a task was added or removed, or a kept task's depends-on changed: the council runs next), unchanged
              (the answers and overrides were recorded, a kept task whose delivers, test contract, files or
              resolves changed was rewritten and named in `edited`, and the mark cleared: back to the stop),
              stale, refused. Writes `apply-result.json`.

    brief     runs plan_recommend.write_brief over the plan as the records hold it: writes the recommender's inputs file
              (`recommend-inputs.json`). Outcomes: briefed, unavailable (any failure to build or write the brief, an
              unreadable plan included; the run then goes straight to the stop, which says no recommendation is
              available). It never refuses and never fails the step. The recommend step after
              `briefed` parks the run `dispatch-refused` when the engine cannot dispatch the recommend worker (a
              configuration fault). On `unavailable` the stored fields hold the failure's class name as `error`
              (never its message, which may hold plan content).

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

import council_inputs  # noqa: E402
import events  # noqa: E402
import found_work  # noqa: E402
import plan_apply  # noqa: E402
import plan_approve  # noqa: E402
import plan_council  # noqa: E402
import plan_dispose  # noqa: E402
import plan_mark  # noqa: E402
import plan_prepare  # noqa: E402
import plan_recommend  # noqa: E402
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
    "council": ("inputs", "refused"),
    "collect": ("collected", "refused"),
    "record": ("recorded", "stale", "refused"),
    "approve": ("approved", "refused"),
    "dispose": ("disposed", "revise", "refused", "stale"),
    "mark": ("marked", "refused"),
    "apply": ("reshaped", "unchanged", "stale", "refused"),
    "brief": ("briefed", "unavailable"),
}
RESULT_FILES = {
    "prepare": "prepare-result.json",
    "gather": "gather-result.json",
    "write": "write-result.json",
    "council": "council-result.json",
    "collect": "collect-result.json",
    "record": "record-result.json",
    "approve": "approve-result.json",
    "dispose": "dispose-result.json",
    "mark": "mark-result.json",
    "apply": "apply-result.json",
    "brief": "brief-result.json",
}
DESIGN_STEP = "design"
PLAN_FILE = "plan.json"
REVIEW_STEP = "review"
SYNTHESIZE_STEP = "synthesize"
FINDINGS_FILE = "findings.json"
COUNCIL_FILE = "council.json"
STOP_STEP = "stop"
REVISE_STEP = "revise"
COUNCIL_STEP = "council"
APPLY_STEP = "apply"
REVISION_FILE = "revision.json"
REVISION_KINDS = plan_apply.KINDS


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


def _branch_attempt(run: slice_steps.Run, step: str, branch: str) -> Path | None:
    """The folder of the latest accepted attempt of `branch` at the latest entry of `step` that holds one."""
    entered = [e["seq"] for e in run.state.events if slice_steps._kind(e) == "step-entered" and e["step"] == step]
    for seq in sorted(entered, reverse=True):
        reports = [e for e in run.state.events if slice_steps._kind(e) == "report-outcome" and e["seq"] == seq
                   and e["branch"] == branch]
        if reports:
            last = max(reports, key=lambda e: e["attempt"])
            return run.root / run_dir.STEPS_DIR / f"{seq:04d}-{step}" / branch / f"attempt-{last['attempt']}"
    return None


def _review_argv(run: slice_steps.Run) -> list[str]:
    argv: list[str] = []
    for branch in plan_council.MEMBERS:
        folder = _branch_attempt(run, REVIEW_STEP, branch)
        if folder is None:
            raise StepFailed("no-review-attempt", f"the run holds no accepted review attempt for {branch}")
        argv += ["--findings", f"{branch}={folder / FINDINGS_FILE}"]
    return argv


def _council_scope(run: slice_steps.Run) -> str:
    """`revision` when the step that routed into the latest council step is the apply step (its `reshaped` outcome
    is the only route there), else `full`. Read from the run's log, never from a worker; the one place the scope is
    decided."""
    entered = sorted((e for e in run.state.events if slice_steps._kind(e) == "step-entered"), key=lambda e: e["seq"])
    seen = [e["step"] for e in entered]
    at = max((i for i, step in enumerate(seen) if step == COUNCIL_STEP), default=0)
    return "revision" if at and seen[at - 1] == APPLY_STEP else "full"


def _council(run: slice_steps.Run, repo: str, runner, step: str) -> str:
    if step == COUNCIL_STEP:
        scope = _council_scope(run)
        argv = ["--parent", run.spec, "--dir", str(run.root), "--repo", repo, "--scope", scope]
        if scope == "revision":
            argv += ["--apply-result", str(run.root / RESULT_FILES[APPLY_STEP])]
        main, what = council_inputs.main, "council_inputs.py"
    elif step == "collect":
        argv, main, what = ["collect", "--dir", str(run.root), *_review_argv(run)], plan_council.main, "plan_council.py"
    else:
        attempt = slice_steps.latest_attempt(run, SYNTHESIZE_STEP)
        if attempt is None:
            raise StepFailed("no-synthesis-attempt", "the run holds no accepted synthesize attempt")
        seq = attempt[0].parent.parent.name.split("-")[0].lstrip("0") or "0"
        argv, main, what = ["record", "--parent", run.spec, "--dir", str(run.root), "--council",
                            str(attempt[0] / COUNCIL_FILE), "--run", run.runid, "--seq", seq,
                            *_review_argv(run)], plan_council.main, "plan_council.py"
    outcome, fields = slice_steps._run_script(main, argv, OUTCOMES[step], runner, what)
    _store(run, step, outcome, fields)
    return outcome


def _stored_file(run: slice_steps.Run, event: dict, path_key: str, hash_key: str, folder: str) -> Path:
    """The file a log event names, which must sit under `folder` of the run directory and hash to the value the
    log recorded."""
    data = event["data"]
    path = (run.root / str(data.get(path_key, ""))).resolve()
    if not (path.is_file() and (run.root.resolve() / folder) in path.parents):
        raise StepFailed("stored-file-missing", f"the run holds no {folder} file the log names")
    if events.short_hash(path.read_bytes()) != data.get(hash_key):
        raise StepFailed("stored-file-tampered", f"a stored {folder} file no longer matches the hash the log recorded")
    return path


def _stop_files(run: slice_steps.Run) -> tuple[Path, Path]:
    """(the operator's reply words, the stop message they answered), both through the log."""
    answers = [e for e in run.state.events if slice_steps._kind(e) == "operator-answer"]
    asks = [e for e in run.state.events if slice_steps._kind(e) == "ask" and e["step"] == STOP_STEP]
    if not answers or not asks:
        raise StepFailed("no-answered-stop", "the log shows no operator answer to a stop")
    latest = max(answers, key=lambda e: (e["seq"], e.get("attempt", 0)))
    return (_stored_file(run, latest, "answerpath", "answersha", "answers"),
            _stored_file(run, max(asks, key=lambda e: e["seq"]), "messagepath", "messagesha", run_dir.STEPS_DIR))


def _decide(run: slice_steps.Run, runner, step: str) -> str:
    if step == "approve":
        argv, main, what = ["--parent", run.spec], plan_approve.main, "plan_approve.py"
    else:
        words, message = _stop_files(run)
        argv, main, what = ["--parent", run.spec, "--reply", str(words), "--shown", str(message)], \
            plan_dispose.main, "plan_dispose.py"
    outcome, fields = slice_steps._run_script(main, argv, OUTCOMES[step], runner, what)
    _store(run, step, outcome, fields)
    return outcome


def _revision_words(run: slice_steps.Run) -> tuple[Path, str]:
    """(the operator's words, their answer kind) of the latest operator answer, which must be a `reply`, read
    through the log and checked against the hash it recorded."""
    answers = [e for e in run.state.events if slice_steps._kind(e) == "operator-answer"]
    if not answers:
        raise StepFailed("not-a-revision-answer", "the log shows no operator answer to a stop")
    latest = max(answers, key=lambda e: (e["seq"], e.get("attempt", 0)))
    kind = latest["data"].get("akind")
    if kind not in REVISION_KINDS:
        raise StepFailed("not-a-revision-answer", "the latest operator answer is not a revision reply")
    return _stored_file(run, latest, "answerpath", "answersha", "answers"), kind


def _revise(run: slice_steps.Run, repo: str, runner, step: str) -> str:
    words, kind = _revision_words(run)
    if step == "mark":
        argv, main, what = ["--parent", run.spec, "--dir", str(run.root), "--reply", str(words), "--kind", kind], \
            plan_mark.main, "plan_mark.py"
    else:
        attempt = slice_steps.latest_attempt(run, REVISE_STEP)
        if attempt is None:
            raise StepFailed("no-revise-attempt", "the run holds no accepted revise attempt")
        argv = ["--parent", run.spec, "--plan", str(attempt[0] / PLAN_FILE), "--revision",
                str(attempt[0] / REVISION_FILE), "--reply", str(words), "--kind", kind, "--dir", str(run.root),
                "--run", run.runid, "--repo", repo]
        main, what = plan_apply.main, "plan_apply.py"
    outcome, fields = slice_steps._run_script(main, argv, OUTCOMES[step], runner, what)
    _store(run, step, outcome, fields)
    return outcome


def _brief(run: slice_steps.Run, runner, step: str) -> str:
    """`briefed` when the recommender's brief was written, else `unavailable`: a failure of any kind to build it is
    the outcome, so a brief that cannot be built does not park the run. A recommend worker the engine cannot
    dispatch (`dispatch-refused`, a retired role) still parks it before the stop: that is a configuration fault."""
    fields: dict = {}
    try:
        plan_recommend.write_brief(runner, run.spec, run.root)
        outcome = "briefed"
    except Exception as failed:
        outcome, fields = "unavailable", {"error": [type(failed).__name__]}
    try:
        _store(run, step, outcome, fields)
    except OSError:
        pass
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
            if a.step == "write":
                outcome = _write(run, a.repo, runner, a.step)
            elif a.step in ("mark", "apply"):
                outcome = _revise(run, a.repo, runner, a.step)
            elif a.step == "brief":
                outcome = _brief(run, runner, a.step)
            elif a.step in ("approve", "dispose"):
                outcome = _decide(run, runner, a.step)
            elif a.step in ("council", "collect", "record"):
                outcome = _council(run, a.repo, runner, a.step)
            else:
                outcome = _prepare(run, a.repo, runner, env, a.step)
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
