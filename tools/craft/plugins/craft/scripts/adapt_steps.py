#!/usr/bin/env python3
"""Adapt steps: the one script every script step of the adapt step file names, and the file check of the worker's
revision file.

    adapt_steps.py --repo R --run RUNID --step survey --spec SPEC [--vault V]

The run engine runs a script step as `python <script> --repo R --run RUNID --step STEPNAME --spec SPEC [--vault V]`
and reads the `{"outcome": O}` JSON line that ends the script's stdout. An adapt run is keyed on the spec, which the
engine hands over in the `--spec` slot, so `SPEC` is that spec's name (bare or `spec/<name>`) and must be the one
the run was opened for. `--vault` is the vault root the run's events live in; it is used to find the run and is
never passed on.

The run adapts the one open slice parent of the spec to the change-history entries (the spec's amends) the operator
names by number. Nothing here reads a record body into what the session is shown: the session sees entry numbers,
who initiated each, and, at the end, the edits that were made.

    survey    finds the spec's open slice parent and the entries it has not adapted to (spec_adapt's
              `not-adapted` list). Outcomes: entries (at least one: the ask comes next), nothing (no open slice
              parent, or every entry already adapted: the run ends saying so), refused (the spec is
              neither ready nor planned, or more than one slice parent is open: the run adapts one). Writes
              `survey-result.json`.
    prepare   reads the operator's answer, a `reply` of entry numbers (digits separated by commas or spaces, and
              nothing else), through the log and checked against the hash it recorded; plans the adaptation for
              exactly those entries and, when an unbuilt task is affected, writes the worker's inputs file
              (`adapt-inputs.json`). The plan is kept in `adapt-plan.json`. Outcomes: revise (a worker revises the
              unbuilt tasks), apply (nothing for a worker to do), refused.
    apply     checks the spec is still ready or planned and the entries still unadapted, then applies the plan with the
              worker's `adapt-revision.json` (found through the run's log, never a path a worker names), to the
              records as they stand now, and to every plan run open for the parent.
              Outcomes: applied, stale (a record changed since the plan: `stale-task`, `stale-parent`,
              `built-task`), refused. Stores the edits as `report` lines of `apply-result.json`.

Every refusal prints a reason code; the result of a refused or stale step holds `reason-code`, `changed` and
`remedy` fields, which the engine's end message shows. Reason codes of this adapter: `bad-answer` (the answer holds
anything but entry numbers), `entry-not-offered` (the entry exists but the slice was not asked to adapt to it),
`nothing-left` (every criterion the slice covers left the spec), `several-open-slices`, `spec-mismatch`,
`no-answer`, `no-revise-attempt`, `plan-unreadable`, plus the reason codes `spec_adapt.py` and the spec readers
refuse with (`spec-not-ready`, `not-a-slice-parent`, `entry-not-found`, `already-adapted`, `bad-entry`,
`built-task`, `stale-task`, `stale-parent`, `unknown-task`, `revision-keys`, ...).

OUTCOMES names, per step, every outcome the adapter can print; the step file must route each of them.

`check_file` is the step file's check of the worker's `adapt-revision.json`: the file must hold exactly the
documented keys (spec_adapt.load_revision), give every drop an explanation (apply refuses a drop without one, so
the worker is sent back for it) and name only tasks of the worker's inputs file.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import events  # noqa: E402
import found_work  # noqa: E402
import run_dir  # noqa: E402
import slice_steps  # noqa: E402
import spec_adapt  # noqa: E402
import spec_parts as sp  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_render import plain  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

PROG = "adapt_steps.py"
OUTCOMES = {
    "survey": ("entries", "nothing", "refused"),
    "prepare": ("revise", "apply", "refused"),
    "apply": ("applied", "stale", "refused"),
}
REVISE_STEP = "revise-tasks"
PLAN_FILE = "adapt-plan.json"
ANSWER_RE = re.compile(r"[0-9]+(?:[ ,]+[0-9]+)*", re.ASCII)
ANSWER_MAX = 200
STALE_CODES = ("stale-task", "stale-parent", "built-task")
EDIT_TEXT_MAX = 1500
REASON_MAX = 300
INITIATED_BY_MAX = 40
REMEDIES = {
    "revision-keys": "write one object {\"tasks\": [...]} whose tasks hold only name, action, explanation and, for a"
    " revise, delivers, test_contract and files",
    "unknown-task": "name only tasks of the inputs file, each once",
    "bad-action": "an action is keep, revise or drop",
    "bad-type": "a field holds the wrong type of value",
    "duplicate-task": "name each task once",
    "unsafe-plan-field": "a delivers, test contract or file failed the plan's shape checks",
    "revision-not-readable": "write the revision file as JSON within the size limit",
}
REFUSED_REMEDY = {
    "nothing-left": "set the slice parent aside, or restore a criterion through /lore:correct, then adapt again",
    "spec-not-ready": "the spec must be ready or planned; adapt again once it is",
    "several-open-slices": "set the slice parents you are not adapting aside, then adapt again",
    "entry-not-offered": "name only entries the question lists",
    "bad-answer": "reply with entry numbers only, such as 2,3, or stop",
    "built-task": "the task was handed to an executor meanwhile; adapt again to see what is left",
}
DEFAULT_REMEDY = "read the reason, fix its cause and run /craft:adapt again"


@dataclasses.dataclass(frozen=True)
class Survey:
    """What an adapt run has to work on: the one open slice parent and, per entry it has not adapted to, who
    initiated it."""

    parent: str | None
    offered: list[tuple[int, str]]


def survey_view(runner, spec: str, vault: str | None = None) -> Survey:
    """The spec's one open slice parent and the entries it has not adapted to, oldest first. Reads only; a
    spec that is not ready, or more than one open slice parent, is a `Refusal`."""
    read = sp.read_spec(runner, sp.bare_spec(spec), vault)
    if read.sidecar.get("status") not in spec_adapt.ADAPTABLE_SPEC_STATUSES:
        raise Refusal("the spec is neither ready nor planned", "spec-not-ready", 1)
    parents = sp.slice_parents(runner, read.vault, read.name, sp.OPEN_STATUS_QUERY, sp.OPEN_STATUSES)
    if not parents:
        return Survey(None, [])
    if len(parents) > 1:
        raise Refusal("more than one slice parent of the spec is open", "several-open-slices", 1)
    parent = parents[0][0]
    numbers = spec_adapt.read_adaptation(runner, read.name, parent, [], vault)["not-adapted"]
    history = read.sidecar.get("change-history") or []
    return Survey(parent, [(n, _initiated_by(history, n)) for n in numbers])


def _initiated_by(history: list, number: int) -> str:
    entry = history[number - 1] if 0 < number <= len(history) and isinstance(history[number - 1], dict) else {}
    return plain(entry.get("initiated-by", ""))[:INITIATED_BY_MAX] or "unknown"


def _line(text) -> str:
    return plain(scrub_credential_shaped(str(text)))


def _quoted(text, limit: int) -> str:
    flat = _line(text if text is not None else "(none)")
    flat = flat[:limit] + (" ..." if len(flat) > limit else "")
    return '"' + flat.replace('"', "'") + '"'


def _store(run: slice_steps.Run, step: str, outcome: str, fields: dict) -> None:
    path = str(run.root / run_dir.result_file(step, run.state.opened["ritual"]))
    sp.write_json_atomically(path, {"step": step, "outcome": outcome, "fields": fields})


def _refused(run: slice_steps.Run, step: str, refusal: Refusal) -> str:
    code = refusal.reason_code
    outcome = "stale" if step == "apply" and code in STALE_CODES else "refused"
    fields = {
        "reason-code": [code],
        "changed": [_quoted_message(refusal)],
        "remedy": [REFUSED_REMEDY.get(code) or REMEDIES.get(code) or DEFAULT_REMEDY],
    }
    _store(run, step, outcome, fields)
    return outcome


def _quoted_message(refusal: Refusal) -> str:
    return _line(str(refusal))[:REASON_MAX]


# -- survey ----------------------------------------------------------------------------------------------------


def _survey(run: slice_steps.Run, runner, vault) -> str:
    view = survey_view(runner, run.spec, vault)
    if view.parent is None:
        said = "Nothing to adapt: the spec has no open slice parent, so no slice is in flight."
    elif not view.offered:
        said = (
            f"Nothing to adapt: slice {_line(view.parent)} has adapted to every change made to the spec "
            "since it began."
        )
    else:
        _store(run, "survey", "entries", {"parent": [view.parent]})
        return "entries"
    _store(run, "survey", "nothing", {"report": [said]})
    return "nothing"


# -- prepare ---------------------------------------------------------------------------------------------------


def _latest_answer(run: slice_steps.Run) -> str:
    """The words of the latest answer the engine stored, its file checked against the recorded hash. The step
    file routes only a `reply` here, so the answer's kind is not read."""
    answers = [e for e in run.state.events if slice_steps._kind(e) == "operator-answer"]
    if not answers:
        raise StepFailed("no-answer", "no answer was recorded for this ask")
    data = max(answers, key=lambda e: (e["seq"], e.get("attempt", 0)))["data"]
    path = (run.root / str(data.get("answerpath", ""))).resolve()
    if not (path.is_file() and (run.root.resolve() / "answers") in path.parents):
        raise StepFailed("answer-unreadable", "the stored answer is not where the engine keeps answers")
    try:
        raw = path.read_bytes()
    except OSError:
        raise StepFailed("answer-unreadable", "the stored answer could not be read") from None
    if events.short_hash(raw) != data.get("answersha"):
        raise StepFailed("operator-answer-tampered", "the stored answer no longer matches the hash the run recorded")
    return raw.decode("utf-8", errors="replace")


def parse_answer(words: str) -> list[int]:
    """The entry numbers an answer names: digits separated by commas or spaces, and nothing else."""
    text = words.strip()
    if len(text) > ANSWER_MAX or not ANSWER_RE.fullmatch(text):
        raise Refusal("the answer must be entry numbers, such as 2,3, and nothing else", "bad-answer", 1)
    return spec_adapt.parse_entry_numbers(",".join(re.split(r"[ ,]+", text)))


def _prepare(run: slice_steps.Run, runner, vault) -> str:
    numbers = parse_answer(_latest_answer(run))
    view = survey_view(runner, run.spec, vault)
    if view.parent is None:
        raise Refusal("the spec has no open slice parent", "not-a-slice-parent", 1)
    plan = spec_adapt.plan_adaptation(runner, run.spec, view.parent, numbers, vault)
    if not set(numbers) <= {n for n, _ in view.offered}:
        raise Refusal("an entry the question did not list was named", "entry-not-offered", 1)
    if plan.nothing_left:
        raise Refusal("every criterion the slice covers left the spec", "nothing-left", 1)
    if plan.needs_worker:
        spec_adapt.write_adapt_inputs(plan, run.root)
    entries = sorted(set(numbers))
    held = {**dataclasses.asdict(plan), "inputs": None}  # task bodies reach the worker only through adapt-inputs.json
    sp.write_json_atomically(str(run.root / PLAN_FILE), {"entries": entries, "plan": held})
    outcome = "revise" if plan.needs_worker else "apply"
    _store(run, "prepare", outcome, {"parent": [plan.parent], "entries": [",".join(map(str, entries))]})
    return outcome


# -- apply -----------------------------------------------------------------------------------------------------


def _load_plan(run: slice_steps.Run) -> tuple[spec_adapt.AdaptPlan, list[int]]:
    doc = slice_steps.read_json(run.root / PLAN_FILE, "plan-unreadable")
    try:
        held = dict(doc["plan"])
        edit = held.pop("covers_edit")
        plan = spec_adapt.AdaptPlan(
            covers_edit=None if edit is None else spec_adapt.CoversEdit(**edit), **held
        )
        return plan, [int(n) for n in doc["entries"]]
    except (KeyError, TypeError, ValueError):
        raise StepFailed("plan-unreadable", "the stored plan is not readable") from None


def _plan_run_dirs(repo: str, parent: str, runner, env, vault, git, now, hostname) -> list[str]:
    """The run directories of the plan runs open for `parent`."""
    ctx = run_dir.Ctx(
        SimpleNamespace(vault=vault), git, env, now or (lambda: datetime.now(timezone.utc)), runner, hostname,
        lambda: secrets.token_hex(3),
    )
    try:
        rows = run_dir.list_open_runs(ctx, repo)
    except run_dir.Refusal:
        raise StepFailed("runs-unreadable", "the open runs could not be listed") from None
    dirs = []
    for row in rows:
        if row["ritual"] == "plan" and row["spec"] == parent:
            found = slice_steps.open_run(repo, row["run"], vault, env=env, git=git, now=now, runner=runner,
                                         hostname=hostname)
            dirs.append(str(found.root))
    return dirs


def _report(result: spec_adapt.AdaptResult, plan: spec_adapt.AdaptPlan) -> list[str]:
    cause = f"Caused by spec change-history {spec_adapt.entries_text(result.entries)}."
    lines = [f"Adapted slice {_line(plan.parent)} to spec change-history {spec_adapt.entries_text(result.entries)}."]
    for edit in result.edits:
        text = (f"- {_line(edit.record)} ({_line(edit.kind)}) Before: {_quoted(edit.before, EDIT_TEXT_MAX)} "
                f"After: {_quoted(edit.after, EDIT_TEXT_MAX)} {cause}")
        if edit.explanation:
            text += f" Worker's reason: {_quoted(edit.explanation, REASON_MAX)}"
        lines.append(text)
    if result.kept:
        lines.append("Kept as they were: " + ", ".join(f"task/{_line(name)}" for name in result.kept) + ".")
    if plan.not_adapted:
        lines.append(
            "Left alone (not adapted to): " + ", ".join(f"entry {n}" for n in plan.not_adapted)
            + ". Run /craft:adapt again to adapt to them."
        )
    return lines


def _apply(run: slice_steps.Run, repo: str, runner, env, events_vault, git, now, hostname) -> str:
    plan, numbers = _load_plan(run)
    spec_adapt.read_adaptation(runner, run.spec, plan.parent, numbers)
    revision = None
    if plan.needs_worker:
        attempt = slice_steps.latest_attempt(run, REVISE_STEP)
        if attempt is None:
            raise StepFailed("no-revise-attempt", "the run holds no accepted revise-tasks attempt")
        revision = attempt[0] / spec_adapt.REVISION_FILE
    dirs = _plan_run_dirs(repo, plan.parent, runner, env, events_vault, git, now, hostname)
    result = spec_adapt.apply_adaptation(runner, plan, revision, dirs, numbers, log_dir=run.root)
    _store(run, "apply", "applied", {"report": _report(result, plan)})
    return "applied"


# -- the file check --------------------------------------------------------------------------------------------


def check_file(path: Path, run_dir: Path | None = None) -> tuple[str, str] | None:
    """None when the worker's revision file holds, else (reason-code, reason): the file passes
    `spec_adapt.load_revision` and names only tasks of the worker's inputs file."""
    try:
        tasks = spec_adapt.load_revision(path)
    except Refusal as refusal:
        return refusal.reason_code, str(refusal)
    unexplained = [t.name for t in tasks if t.action == "drop" and not t.explanation.strip()]
    if unexplained:
        return "drop-without-explanation", "a drop needs the worker's explanation of what it left undelivered"
    if run_dir is None:
        return None
    try:
        held = json.loads((Path(run_dir) / spec_adapt.INPUTS_FILE).read_text(encoding="utf-8"))
        allowed = {t["name"] for t in held["tasks"]}
    except (OSError, ValueError, KeyError, TypeError):
        return "inputs-unreadable", "the run's inputs file could not be read"
    outside = [t.name for t in tasks if t.name not in allowed]
    if outside:
        return "unknown-task", "a task outside the inputs file is named"
    return None


# -- the command -----------------------------------------------------------------------------------------------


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
        try:
            if a.step == "survey":
                outcome = _survey(run, runner, None)
            elif a.step == "prepare":
                outcome = _prepare(run, runner, None)
            else:
                outcome = _apply(run, a.repo, runner, env, a.vault, git, now, hostname)
        except Refusal as refusal:
            outcome = _refused(run, a.step, refusal)
    except StepFailed as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: {failed.code}", file=sys.stderr)
        return 2
    print(f"{a.step}: {outcome}")
    print(json.dumps({"outcome": outcome}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
