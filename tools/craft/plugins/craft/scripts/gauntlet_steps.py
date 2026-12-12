#!/usr/bin/env python3
"""Gauntlet steps: the one script every script step of the gauntlet step file names.

    gauntlet_steps.py --repo R --run RUNID --step prepare --spec SPEC [--vault V]

The run engine runs a script step as `python <script> --repo R --run RUNID --step STEPNAME --spec SPEC [--vault V]`
and reads the `{"outcome": O}` JSON line that ends the script's stdout. A gauntlet run is keyed on the spec, which
the engine hands over in the `--spec` slot, so `SPEC` is that spec's name (bare or `spec/<name>`) and must be the
one the run was opened for. `--vault` is the vault root the run's events live in; it is used to find the run and
is never passed on.

    prepare   runs gauntlet_prepare.py's checks over the run directory: the spec must be a draft spec that passes
              the criterion gate and the decisions check, and its inputs file (`gauntlet-inputs.json`) is written
              for the reviewers. Outcomes: prepared, refused. A refusal's stored result holds `reason-code`,
              `changed` (the gate's detail, when it gave one) and `remedy`, which the engine's end message shows.

    fine-reply  decides where a reply at the fine stop goes: a reply that holds nothing but exact approval lines
              (human_only.py's own reading) goes to `accept`, any other words, a line among them or not, go on to
              the fine drafter by way of fine-inputs, so it reads the spec as it
              stands now (an accept that landed edits has moved it). Outcomes: approval, words.

    accept    runs gauntlet_accept.py over the words of the latest operator answer: the writes that accept the fine
              stop, in order, each recorded in the run's write ledger. Outcomes: accepted (the run ends), refused or
              stale (back to the fine stop, with `lines` the stop shows as what just happened).

    collect   reads the `findings.json` of each reviewer step's latest accepted attempt (found through the run's log,
              never a path a worker names) and runs gauntlet_findings.py's collect: it writes the judge inputs
              (`judge-inputs.json`) and names the reviewers that reported and those that failed. Outcomes:
              collected, refused (no reviewer reported, or the inputs file is gone; `reason-code` and `remedy`).

    number    runs gauntlet_judge.py's number over the `judgement.json` of the judge step's latest accepted attempt
              (found through the run's log): it gives each design change the number it keeps across rounds and writes
              the run's `design-changes.json`. Outcomes: numbered (`numbers`), refused (no accepted judgement, or it no
              longer holds; `reason-code` and `remedy`).

    go        the operator's go at the direction stop: runs only while no design change is open (the latest numbering
              holds none). Outcomes: proceeded, refused (`reason-code` design-changes-open and `remedy`; the stop is
              asked again, saying so).

    settle    stores what the answer reader read from the operator's latest words (gauntlet_answer.settle, over the
              `reading.json` of the read step's latest accepted attempt and the stored answer the log names, which must
              still hash to the value the log recorded). Its outcome is the stop to ask next: `confirm` once the
              reading is stored, or the stop the words answered (`direction` or `confirm`) when the reading was a
              question or was refused (`reason-code` and `remedy`; that stop's notice says so, a question gives none).

    write     the operator's confirmation at the confirm stop: gauntlet_settle.write builds the write from the stored
              settlements, the judgement's edits and the spec (the same function that built the confirm message), checks
              it against the message the log shows was displayed and writes it in one revision-checked write, recorded
              in the run's write ledger. Outcomes: written (`revision`), open (a design change is open or needs a
              reason; the confirm stop is asked again), stale (the spec or an edit no longer matches what was shown; the
              confirm stop is asked again) and refused (what the run holds differs from what was shown, or an edit would
              leave a decision landing pointing at nothing; the confirm stop is asked again showing what the run holds
              now). Every refusal carries `reason-code`, `remedy` and, for the design changes it names, `changed`. A
              write lore rejects fails the step (`spec-write-failed`, exit 2) with nothing written and no retry; running
              the step again resumes through the ledger.

    rerun     the operator's re-run answer at the direction stop: the first reviewer the latest collect named as
              failed is run again. Its outcome is that reviewer's step name (one of gauntlet_findings.REVIEWERS), or
              refused (`reason-code` no-failed-reviewer and `remedy`; the stop is asked again, saying so).

    fine-inputs  once the direction is settled (written) or holds (proceeded): gauntlet_fine.prepare writes the fine
              worker's input (`fine-inputs.json`: the spec as it reads now with the direction edits applied, the fine
              list's findings, the criteria a class may be proposed for) from the spec and the judge's latest accepted
              attempt. Outcomes: prepared, refused (`reason-code` and `remedy`).

    sift      gauntlet_fine.sift over the `fine-draft.json` of the fine step's latest accepted attempt: it decides from
              each drafted edit and class proposal where it goes. Outcomes: direction (something reaches the design and
              is sent back as a design change; `returned` names the numbers), fine (`fine-set.json` is written for the
              fine stop), refused (the draft no longer holds; `reason-code` and `remedy`).

Each step's result is kept in the run directory as `<step>-result.json` (`{step, outcome, fields}`), every
`key: value` line of the step's output grouped by key. OUTCOMES names, per step, every outcome the adapter can print;
the step file must route each of them. An unreadable run, or a step run for another spec than the run's, is a
failed step: stderr gets `gauntlet_steps.py: reason-code: <code>` and the exit is 2.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import found_work  # noqa: E402
import gauntlet_findings  # noqa: E402
import gauntlet_fine  # noqa: E402
import gauntlet_judge  # noqa: E402
import gauntlet_accept  # noqa: E402
import gauntlet_answer  # noqa: E402
import gauntlet_prepare  # noqa: E402
import gauntlet_render  # noqa: E402
import gauntlet_settle  # noqa: E402
import human_only  # noqa: E402
import run_dir  # noqa: E402
import slice_steps  # noqa: E402
import plan_steps  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

PROG = "gauntlet_steps.py"
OUTCOMES = {
    "prepare": ("prepared", "refused"),
    "collect": ("collected", "refused"),
    "number": ("numbered", "refused"),
    "go": ("proceeded", "refused"),
    "rerun": (*gauntlet_findings.REVIEWERS, "refused"),
    "settle": ("direction", "confirm"),
    "write": ("written", "open", "stale", "refused"),
    "fine-inputs": ("prepared", "refused"),
    "sift": ("fine", "direction", "refused"),
    "fine-reply": ("approval", "words"),
    "accept": ("accepted", "refused", "stale"),
}
REMEDIES = {
    "design-changes-open": "settle the design changes in your own words, or ask for a failed reviewer to be re-run",
    "no-failed-reviewer": "every reviewer reported, so there is nothing to re-run; answer the design changes in words",
}
_OUTCOME_OF = {"inputs": "prepared", "refused": "refused"}


def _store(run: slice_steps.Run, step: str, outcome: str, fields: dict) -> None:
    path = str(run.root / run_dir.result_file(step, run.state.opened["ritual"]))
    sp.write_json_atomically(path, {"step": step, "outcome": outcome, "fields": fields})


def _prepare(run: slice_steps.Run, repo: str, runner, vault) -> str:
    args = argparse.Namespace(spec=run.spec, repo=repo, vault=None)
    done = gauntlet_prepare.prepare(runner, args, run.root)
    outcome = _OUTCOME_OF[done.name]
    fields: dict[str, list[str]] = {}
    for line in done.lines:
        key, _, value = line.partition(": ")
        fields.setdefault(key, []).append(value)
    if outcome == "refused":
        fields["changed"] = fields.pop("detail", [])
    _store(run, "prepare", outcome, fields)
    return outcome


def _accepted(run: slice_steps.Run) -> dict[str, Path]:
    accepted = {}
    for name in gauntlet_findings.REVIEWERS:
        found = slice_steps.latest_attempt(run, name)
        if found is not None:
            accepted[name] = found[0]
    return accepted


def _collect(run: slice_steps.Run) -> str:
    outcome, fields = gauntlet_findings.collect(run.root, _accepted(run))
    _store(run, "collect", outcome, fields)
    return outcome


def _number(run: slice_steps.Run) -> str:
    found = slice_steps.latest_attempt(run, "judge")
    if found is None:
        outcome, fields = "refused", {"reason-code": ["judgement-missing"],
                                      "remedy": [gauntlet_judge.REMEDIES["judgement-missing"]]}
    else:
        outcome, fields = gauntlet_judge.number(run.root, found[0])
    _store(run, "number", outcome, fields)
    return outcome


def _refuse(code: str) -> tuple[str, dict]:
    return "refused", {"reason-code": [code], "remedy": [REMEDIES[code]]}


def _go(run: slice_steps.Run) -> str:
    outcome, fields = ("proceeded", {}) if not gauntlet_render.current_changes(run.root) \
        else _refuse("design-changes-open")
    _store(run, "go", outcome, fields)
    return outcome


def _rerun(run: slice_steps.Run) -> str:
    failed = gauntlet_render.failed_reviewers(run.root, run.state.opened["ritual"])
    outcome, fields = (failed[0], {"reviewer": [failed[0]]}) if failed else _refuse("no-failed-reviewer")
    _store(run, "rerun", outcome, fields)
    return outcome


def _settle(run: slice_steps.Run) -> str:
    """Store what the answer reader read from the operator's latest words, then route to the stop the words answered
    (a question or a refusal leaves that stop to be asked again) or, once settled, to the confirm stop."""
    came = slice_steps.last_entered(run, ("direction", "confirm")) or "direction"
    found = slice_steps.latest_attempt(run, "read")
    if found is None:
        raise StepFailed("no-reading", "the run holds no accepted reading of an operator answer")
    outcome, fields = gauntlet_answer.settle(run.root, found[0], _answer_words(run, "no-reading"))
    routed = {"settled": "confirm", "question": came, "refused": came}[outcome]
    _store(run, "settle", routed, fields)
    return routed


def _answer_words(run: slice_steps.Run, missing: str) -> str:
    """The words of the operator's latest answer, read through the log (they must still hash to what it recorded)."""
    answers = [e for e in run.state.events if slice_steps._kind(e) == "operator-answer"]
    if not answers:
        raise StepFailed(missing, "the run holds no operator answer")
    path = plan_steps._stored_file(run, max(answers, key=lambda e: (e["seq"], e.get("attempt", 0))),
                                   "answerpath", "answersha", "answers")
    return run_dir.read_regular_text(path)


def _shown_confirm(run: slice_steps.Run) -> str:
    """The message the latest confirm stop displayed, read through the log (it must still hash to what the log
    recorded)."""
    asks = [e for e in run.state.events if slice_steps._kind(e) == "ask" and e["step"] == "confirm"]
    if not asks:
        raise StepFailed("no-confirm-stop", "the log shows no confirm stop to write from")
    path = plan_steps._stored_file(run, max(asks, key=lambda e: e["seq"]), "messagepath", "messagesha",
                                   run_dir.STEPS_DIR)
    return run_dir.read_regular_text(path)


def _write(run: slice_steps.Run, runner) -> str:
    unnoticed = slice_steps.Run(run.root, SimpleNamespace(events=[], opened=run.state.opened), run.runid)
    outcome, fields = gauntlet_settle.write(
        run.root, view=gauntlet_render.confirm_view(unnoticed, runner), shown=_shown_confirm(run),
        vault=sw.resolve_vault(runner, run.spec, None), runner=runner)
    _store(run, "write", outcome, fields)
    return outcome


def _fine_inputs(run: slice_steps.Run, runner) -> str:
    found = slice_steps.latest_attempt(run, "judge")
    if found is None:
        outcome, fields = "refused", {"reason-code": ["judgement-missing"],
                                      "remedy": [gauntlet_judge.REMEDIES["judgement-missing"]]}
    else:
        outcome, fields = gauntlet_fine.prepare(run.root, sp.read_spec(runner, run.spec, None), found[0])
    _store(run, "fine-inputs", outcome, fields)
    return outcome


def _sift(run: slice_steps.Run, runner) -> str:
    found = slice_steps.latest_attempt(run, "fine")
    if found is None:
        raise StepFailed("no-draft", "the run holds no accepted fine draft")
    outcome, fields = gauntlet_fine.sift(run.root, found[0], runner=runner,
                                         vault=sw.resolve_vault(runner, run.spec, None))
    _store(run, "sift", outcome, fields)
    return outcome


def _fine_reply(run: slice_steps.Run) -> str:
    """Route the operator's reply at the fine stop: a reply of nothing but exact approval lines is an acceptance,
    any other words are asked of the fine drafter again."""
    words = _answer_words(run, "no-answer")
    outcome = "approval" if human_only.only_approval_lines(words) else "words"
    ignored = sorted(human_only._approved_ids(words)) if outcome == "words" else []
    _store(run, "fine-reply", outcome, {"approval-lines-not-taken": ignored})
    return outcome


def _accept(run: slice_steps.Run, runner) -> str:
    outcome, fields = gauntlet_accept.accept(
        run.root, spec=run.spec, vault=sw.resolve_vault(runner, run.spec, None),
        words=_answer_words(run, "no-answer"), runner=runner)
    _store(run, "accept", outcome, fields)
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
        if run.spec != a.spec.removeprefix("spec/"):
            raise StepFailed("spec-mismatch", "the run was opened for a different spec")
        outcome = (_prepare(run, a.repo, runner, a.vault) if a.step == "prepare"
                   else _collect(run) if a.step == "collect" else _go(run) if a.step == "go"
                   else _rerun(run) if a.step == "rerun" else _settle(run) if a.step == "settle"
                   else _write(run, runner) if a.step == "write"
                   else _fine_inputs(run, runner) if a.step == "fine-inputs"
                   else _fine_reply(run) if a.step == "fine-reply" else _accept(run, runner) if a.step == "accept"
                   else _sift(run, runner) if a.step == "sift" else _number(run))
    except StepFailed as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: {failed.code}", file=sys.stderr)
        return 2
    print(f"{a.step}: {outcome}")
    print(json.dumps({"outcome": outcome}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
