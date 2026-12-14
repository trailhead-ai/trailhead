#!/usr/bin/env python3
"""Slice prepare: the slice step file's `prepare` script step. It carries the mechanical checks that come before a
slice is proposed and reports which way the step goes. It writes no record but the reopening and the expiry.

    slice_prepare.py --spec S --dir DIR [--run RUNID] [--repo R] [--vault V] [--after-check]

The writes it makes are found_work.py's `reopen-abandoned` and then its `expire-stale` (their library entries,
through the operator's lore session), run on each pass once the spec is ready, no slice is open and the ledger is
certified, before the inputs are gathered, so an entry folded into a slice that was dropped or superseded is open in
them again and an open entry whose staleness clock ran out is dropped from them. A move either cannot make leaves
the entry as it was for the next pass and never changes the outcome; it adds the line `note: reopen-abandoned:
<reason-code>` or `note: expire-stale: <reason-code>` to the result for the operator to read. Each entry the expiry
dropped adds `note: expired: spec/<name>#F<n> | <title> | <reason>` (the line `expire-stale` prints), so the slice
run shows the operator every expiry in one summary. The expiry's "today" is the UTC day of the `now` clock `main`
is given (the current time by default).

`S` is a bare spec name or `spec/<name>`; it must match the safe-name shape with no `..` segment and no leading
`-` (give such a value as `--spec=<value>`). `DIR` is the run directory the files below land in. `--run` is this
run's id (events.RUNID_RE): a slice parent carrying the label `craft/slice-run=<RUNID>` is one this run created.
`--repo` is the workspace root (or lone checkout) whose members the pull request check reads (default: the current
directory). `--after-check` says the check-entries step has run, so entries still without a verdict no longer send
the step back to it.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome, a refusal
included, so the engine branches on the line alone. Exit 2 (stderr `slice_prepare.py: reason-code: ...`) is a
script that could not run: bad usage or an unexpected failure. Checks run in this order and the first to fire
decides (the pull request check, `pr-open`, `pr-closed` and `unshipped` below, comes after the open-slice guard
and before the reopen write):

    refused     `reason-code: <code>` and `remedy: <words>`. Codes: invalid-name (the spec argument), spec-not-found,
                status-draft (remedy: run the gauntlet), status-planned (continue with execute on its plan parent),
                status-superseded and status-dropped (a new spec if further work belongs); then a search or read
                failure (lore-failed, search-truncated, ...), invalid-name for a record name read from lore, or
                the gate's own code when ledger_gate.py or candidate_set.py refuses the reconciled ledger.
                A search that errors is never read as "no open slice".
    complete    `ended: already-complete` (the spec's status is complete) or `ended: criteria-met` (no candidate
                is left and the ledger is certified complete). Nothing is written here; ending the loop is a
                later step's write.
    adopt       `adopt: task/<name>`: an open slice parent carries this run's id.
    open-slice  one `open-slice: task/<name> | <title> | <code>` per open slice parent that is not stuck on a
                manual check; <code> is pending_check.py's reason (build-unfinished, parent-blocked, ...) or
                `unread`. A task linked to the spec without the label `craft/slice-parent` is not an open slice.
    pr-open     `parent: task/<name>`, `branch: <label>`, `repo: OWNER/REPO`, `number: N`, `others: K`: a done
                slice parent's pull request is open, so no further slice is started and nothing is written. The
                parent is the first by id of the done parents in the deciding state; repo and number name its
                pull request and K counts the other done parents in the same state.
    pr-closed   the same lines: a pull request was closed without merging.
    unshipped   `parent` and `branch` only (first by id): a done slice's branch is built and has no pull request yet.
                Over several done parents the strongest of open, closed, unshipped decides, in that order; merged
                ones fall through to the candidates. Each done parent with a `craft/branch` label is resolved
                against the forge by that branch name (ship_state.py, one forge budget for the whole pass); one
                without the label is skipped with a note. A refusal there is `outcome: refused` with
                `reason-code`, `detail` (the fixed detail line) and the fields ship_state pins (`detail-code`,
                `member`, `branch`, `worktree`, `repo`, `number`, those that are set); it carries no remedy line.
    needs-check `items: <n>`, `items-file: DIR/items.json` (and DIR/open-entries.json beside it) and
                `check-parent: task/<name>`: open follow-up entries carry no verdict and a done or dropped slice
                parent exists to check them under. After the check-entries step, run again with --after-check.
    waiting     `waiting: AC1, ...`: no candidate is left because the rest wait on a manual check or are set aside.
    stopped     `reason-code: entries-folded` (`entries-folded: F1, ...`) or `reason-code:
                completion-not-certified`: no candidate is left and the spec cannot be certified complete.
    candidates  `basis: gate-certified|legacy-prose-match`, `candidates: AC1, ...` (or none), `inputs:
                DIR/slice-inputs.json` (spec_parts.py's file) and one `close-stuck: task/<name> | AC1, ...` per
                open parent stuck only on its manual check, for the proposal to carry. Also the outcome when
                no candidate is left but open follow-up entries or entries awaiting the operator remain: the
                proposer decides on those.

Open parents that are stuck do not stop the step. Otherwise reads only: the open-slice guard filters by the
`craft/slice-parent` label, the ledger is reconciled in memory, then ledger_gate.py and candidate_set.py run over
the reconciled body.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import events  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import ship_state  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "slice_prepare.py"
BRANCH_LABEL = "craft/branch"
INPUTS_FILE = "slice-inputs.json"
ITEMS_FILE = "items.json"
_STATUS_REFUSALS = {
    "draft": ("status-draft", "run /craft:gauntlet on the spec until it is ready, then slice it again"),
    "planned": (
        "status-planned",
        "the spec was planned whole; continue with /craft:execute against its plan parent instead of slicing",
    ),
    "superseded": ("status-superseded", "a superseded spec takes no slice; further work starts as a new spec"),
    "dropped": ("status-dropped", "a dropped spec takes no slice; further work starts as a new spec"),
}
_GATE_REMEDY = {
    1: "correct the offending record and run this step again; never edit a ledger line by hand",
    2: "fix the spec record or the parent record the code names and run this step again",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


class _Outcome(Exception):
    def __init__(self, name: str, *lines: str):
        self.name = name
        self.lines = lines


def _refused(code: str, remedy: str) -> _Outcome:
    return _Outcome("refused", f"reason-code: {code}", f"remedy: {remedy}")


_SHIP_STRENGTH = {"open": 3, "closed": 2, "unshipped": 1, "merged": 0}
_SHIP_OUTCOME = {"open": "pr-open", "closed": "pr-closed", "unshipped": "unshipped"}


def _ship_gate(runner, read, args, notes, forge, clock) -> None:
    """Read the pull request state of every done slice parent; raise the outcome when one is open, closed or
    unshipped, or a refusal; return when every one is merged or unlabelled."""
    parents = []
    for name, sidecar, _ in sp.slice_parents(runner, read.vault, read.name, "status:done", ("done",)):
        label = gather._labels(sidecar).get(BRANCH_LABEL)
        if label is None:
            notes.append(f"no craft/branch label on task/{name}, so its pull request was not read")
        else:
            parents.append((f"task/{name}", label))
    if not parents:
        return
    result = ship_state.read_ship_states(args.repo, parents, forge or ship_state.run_gh, clock or time.monotonic)
    if result.refusal is not None:
        raise _Outcome("refused", *result.refusal.lines())
    branches = dict(parents)
    state = max((result.states[parent] for parent in branches), key=_SHIP_STRENGTH.__getitem__)
    if not _SHIP_STRENGTH[state]:
        return
    sharing = sorted(parent for parent in branches if result.states[parent] == state)
    deciding = sharing[0]
    lines = [f"parent: {deciding}", f"branch: {branches[deciding]}"]
    if state != "unshipped":
        pull = result.pulls[deciding]
        lines += [f"repo: {pull.repo}", f"number: {pull.number}", f"others: {len(sharing) - 1}"]
    raise _Outcome(_SHIP_OUTCOME[state], *lines)


def _write_check_files(runner, state: sp.Gathered, out_dir: Path) -> int:
    args = SimpleNamespace(spec=f"spec/{state.read.name}", dir=str(out_dir), vault=state.read.vault, recheck=False)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            found_work.check_files_command(args, runner)
    except found_work.Refusal as err:
        raise Refusal("the entries could not be listed for checking", err.reason_code, 2)
    return len(json.loads((out_dir / ITEMS_FILE).read_text(encoding="utf-8")))


def _reopen_note(runner, read) -> str | None:
    """Reopen the entries of ended slices; None when it succeeded, else the note naming its reason-code."""
    code, _, err = found_work.reopen_abandoned(f"spec/{read.name}", runner, None, vault=read.vault, phase="Slice")
    if code == 0:
        return None
    reasons = [line.removeprefix("reason-code: ") for line in err if line.startswith("reason-code: ")]
    return f"reopen-abandoned: {reasons[0] if reasons else 'unknown'}"


def _expire_notes(runner, read, now) -> list[str]:
    """Stamp and expire the spec's stale open entries; one `expired: ...` note per entry that expired, then, when the
    pass did not fully succeed, the note naming its reason-code."""
    code, text, err = found_work.expire_stale(
        f"spec/{read.name}", runner, None, vault=read.vault, phase="Slice", today=found_work.utc_day(now)
    )
    notes = [line for line in text.splitlines() if line.startswith("expired: ")]
    if code != 0:
        reasons = [line.removeprefix("reason-code: ") for line in err if line.startswith("reason-code: ")]
        notes.append(f"expire-stale: {reasons[0] if reasons else 'unknown'}")
    return notes


def _decide(
    runner, args, out_dir: Path, notes: list[str] | None = None, forge=None, clock=None, now=None
) -> _Outcome:
    try:
        name = sp.bare_spec(args.spec)
    except Refusal as r:
        raise _refused(r.reason_code, "pass a spec name made of letters, digits, '.', '_', '-' and '/'")
    try:
        read = sp.read_spec(runner, name, args.vault)
    except Refusal as r:
        raise _refused(r.reason_code, "name a spec record that exists in exactly one vault")
    status = read.sidecar.get("status")
    if status == "complete":
        raise _Outcome("complete", "ended: already-complete")
    if status != "ready":
        code, remedy = _STATUS_REFUSALS.get(status, ("status-not-ready", "only a ready spec can be sliced"))
        raise _refused(code, remedy)
    parents = sp.classify_open_parents(runner, read, args.run)
    if parents["adopt"]:
        raise _Outcome("adopt", f"adopt: task/{parents['adopt']}")
    if parents["blocking"]:
        raise _Outcome(
            "open-slice",
            *(f"open-slice: task/{n} | {title} | {code}" for n, title, code in parents["blocking"]),
        )
    _ship_gate(runner, read, args, notes if notes is not None else [], forge, clock)
    sp.gather_state(runner, read, parents)  # result discarded: this call is a gate that refuses before the reopen write
    note = _reopen_note(runner, read)
    expired = _expire_notes(runner, read, now)
    if notes is not None:
        notes += [note] if note else []
        notes += expired
    read = sp.read_spec(runner, name, args.vault)
    state = sp.gather_state(runner, read, parents)
    tokens = state.tokens
    if not args.after_check and any(not e.verdicts for e in sp.open_entries(state.reconciled)):
        if state.check_parent is not None:
            count = _write_check_files(runner, state, out_dir)
            if count:
                raise _Outcome(
                    "needs-check",
                    f"items: {count}",
                    f"items-file: {out_dir / ITEMS_FILE}",
                    f"check-parent: task/{state.check_parent}",
                )
    if tokens is not None and not tokens["candidates"]:
        if tokens["waiting"]:
            raise _Outcome("waiting", f"waiting: {', '.join(tokens['waiting'])}")
        if tokens["entries-folded"] and not tokens["entries-open"]:
            raise _Outcome(
                "stopped", "reason-code: entries-folded", f"entries-folded: {', '.join(tokens['entries-folded'])}"
            )
        entries_left = tokens["entries-open"] or tokens["entries-awaiting-operator"]
        if not entries_left:
            if tokens["complete-eligible"]:
                raise _Outcome("complete", "ended: criteria-met")
            raise _Outcome("stopped", "reason-code: completion-not-certified")
    inputs = out_dir / INPUTS_FILE
    sp.write_json_atomically(str(inputs), sp.build_inputs(state))
    shown = ", ".join(tokens["candidates"]) if tokens and tokens["candidates"] else "none"
    return _Outcome(
        "candidates",
        f"basis: {state.basis}",
        f"candidates: {shown}",
        f"inputs: {inputs}",
        *(f"close-stuck: task/{n} | {', '.join(ids)}" for n, ids in parents["stuck"]),
    )


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--spec", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--run")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--vault")
    ap.add_argument("--after-check", action="store_true")
    args = ap.parse_args(argv)
    if args.run is not None and not events.RUNID_RE.fullmatch(args.run):
        raise Refusal("--run must be a run id", "invalid-arguments", 2)
    if not Path(args.repo).is_dir():
        raise Refusal("--repo must be an existing directory", "invalid-arguments", 2)
    return args


def main(argv: list[str], runner=None, forge=None, clock=None, now=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        out_dir = Path(args.dir)
        if not out_dir.is_dir():
            raise Refusal("--dir must be an existing directory", "invalid-arguments", 2)
        notes: list[str] = []
        try:
            outcome = _decide(runner, args, out_dir, notes, forge, clock, now)
        except Refusal as r:
            if r.exit_code == 2 and r.reason_code in ("invalid-arguments", "unsafe-output"):
                raise
            outcome = _refused(r.reason_code, _GATE_REMEDY[r.exit_code if r.exit_code in _GATE_REMEDY else 2])
        except _Outcome as done:
            outcome = done
    except Refusal as r:
        return emit_refusal(PROG, r)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome.name}")
    for line in (*outcome.lines, *(f"note: {n}" for n in notes)):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
