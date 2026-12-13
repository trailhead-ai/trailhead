#!/usr/bin/env python3
"""Gauntlet prepare: the gauntlet step file's `prepare` step. It checks the spec may be reviewed, gathers the gate
lines and the maturity block, and writes the one private file every reviewer reads in place of a record.

    gauntlet_prepare.py --spec S --dir DIR [--repo R] [--vault V]

`S` is a bare spec name or `spec/<name>`; it must match the safe-name shape, and an id of another kind (`adr/...`,
`task/...`) is refused before any lore call. `DIR` is the run directory the inputs file lands in. `R` is the
repository whose `CLAUDE.md`, when it has one, is the agent-instruction file the maturity resolution falls back on
(default: the current directory).

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome, a refusal
included. Exit 2 (stderr `gauntlet_prepare.py: reason-code: ...`) is a script that could not run: bad usage or an
unexpected failure. Nothing is written to a record, and a refusal writes no inputs file.

    inputs    `inputs: <path>`, then one `note: <text>` per note: `gauntlet-inputs.json` was written.
    refused   `reason-code: <code>`, `remedy: <words>` and, when a gate named what is at fault, `detail: <text>`
              (scrubbed). Codes: invalid-name; not-a-spec (an adr, a task or another record kind); spec-not-found;
              status-not-draft (a settled spec is not reviewed again); the criterion gate's own code
              (duplicate-acceptance-criteria-heading, unterminated-masked-region, empty-stdin, non-utf8-stdin,
              stdin-too-large), else integrity-violation (exit 1: an implementation-identifier span or a missing or
              unsanctioned verification trailer) or no-acceptance-criteria (no heading at all); the decisions
              check's own code on its exit 2 (decisions-cutoff-unset, missing-created-at, unparseable-created-at,
              duplicate-decisions-heading, ...); the maturity renderer's own code (a refused stamp, or an
              agent-instruction file it cannot read). A spec with no `**ACn.**` identifiers is the one criterion
              gate exit 2 that proceeds, with a note that the criterion-content bars were not applied.

The ready gate runs once as advisory output: its `ready-refusal:` lines are kept as input and never stop the run; an
exit 2 from it (a gap task's vault could not be read) adds a note and goes on. A decisions-check finding is an input
line and never stops the run either.

`gauntlet-inputs.json` is written atomically with mode 0600 and holds exactly these keys (INPUT_KEYS), each text
neutralized and credential-scrubbed:

    spec            the bare spec name
    title           the spec's title
    revision        the spec's revision when it was read: the anchor the stale-spec state compares to
    body            the spec body
    notes           texts the reviewers and the operator are owed (the legacy carve-out, an unreadable gap task)
    ready_lines     the ready gate's `ready-refusal:` lines
    decision_lines  the decisions check's output lines (`decisions-check: ok`, `decision-finding: ...` or the
                    `decisions-check: skipped ...` line)
    maturity        {level, basis, block}: maturity_bars.py's calibration block for the spec
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import criterion_gate  # noqa: E402
import decisions_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import maturity_bars  # noqa: E402
import plan_prepare  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import Refusal, clip, emit_refusal, safe  # noqa: E402

PROG = "gauntlet_prepare.py"
INPUTS_FILE = "gauntlet-inputs.json"
INPUT_KEYS = ("spec", "title", "revision", "body", "notes", "ready_lines", "decision_lines", "maturity")
OTHER_KINDS = ("adr", "task", "lesson", "area")
DETAIL_MAX = 400
LEGACY_NOTE = "this spec declares no criterion identifiers, so the criterion-content bars were not applied"
_GATE_PREFIX = "criterion-gate: "
_REMEDIES = {
    "invalid-name": "pass a spec name made of letters, digits, '.', '_', '-' and '/'",
    "not-a-spec": "the gauntlet reviews a spec record; an adr is authored through distill, not reviewed here",
    "spec-not-found": "name a spec record that exists in exactly one vault",
    "status-not-draft": "only a draft spec is reviewed; a settled spec is not re-gauntleted, new thinking starts a "
    "new spec",
    "integrity-violation": "repair the criteria the detail names and run the review again",
    "no-acceptance-criteria": "give the spec an '## Acceptance Criteria' section and run the review again",
    "decisions-cutoff-unset": "set the decision-list cutoff in decisions_gate.py, then run the review again",
}
_DEFAULT_REMEDY = "correct the spec or the setting the reason code names and run the review again"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


class Outcome(Exception):
    def __init__(self, name: str, *lines: str):
        self.name = name
        self.lines = lines


def _refused(code: str, remedy: str | None = None, detail: str | None = None) -> Outcome:
    lines = [f"reason-code: {code}", f"remedy: {remedy or _REMEDIES.get(code, _DEFAULT_REMEDY)}"]
    if detail:
        lines.append(f"detail: {clip(safe(' '.join(detail.split())), DETAIL_MAX)}")
    return Outcome("refused", *lines)


def _lines(text: str) -> str:
    return "\n".join(safe(line) for line in text.split("\n"))


def _gate_output(err: str) -> tuple[str | None, str | None, list[str]]:
    """(reason-code, reason, ready-refusal lines) read from what the criterion gate printed on stderr."""
    code = reason = None
    ready: list[str] = []
    for line in err.splitlines():
        text = line.removeprefix(_GATE_PREFIX)
        if text.startswith("reason-code: "):
            code = text.removeprefix("reason-code: ").strip()
        elif text.startswith("reason: "):
            reason = text.removeprefix("reason: ")
        elif text.startswith("ready-refusal: "):
            ready.append(text)
    return code, reason, ready


def _criterion_gate(runner, body: str, notes: list[str]) -> None:
    raw = body.encode("utf-8")
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code, carve_out = criterion_gate.certify_outcome(False, raw, runner)
    if code == 0:
        return
    if carve_out is not None:
        notes.append(LEGACY_NOTE)
        return
    reason_code, reason, _ = _gate_output(err.getvalue())
    fallback = "integrity-violation" if code == 1 else "no-acceptance-criteria"
    raise _refused(reason_code or fallback, detail=reason)


def _ready_gate(runner, body: str, notes: list[str]) -> list[str]:
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code, carve_out = criterion_gate.certify_outcome(True, body.encode("utf-8"), runner)
    reason_code, _, ready = _gate_output(err.getvalue())
    if code == 2 and carve_out is None:
        notes.append(f"the ready gate could not check everything ({reason_code or 'unreadable'})")
    return [safe(line) for line in ready]


def _decisions(read: sp.SpecRead) -> list[str]:
    envelope = json.dumps({"body": read.body, "sidecar": read.sidecar}).encode("utf-8")
    out, err = io.StringIO(), io.StringIO()
    held = sys.stdin
    sys.stdin = SimpleNamespace(buffer=io.BytesIO(envelope))
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = decisions_gate.main(["check", "--record-json"])
    finally:
        sys.stdin = held
    if code != 0:
        codes = [ln.partition("reason-code: ")[2] for ln in err.getvalue().splitlines() if "reason-code: " in ln]
        reasons = [ln.partition("reason: ")[2] for ln in err.getvalue().splitlines() if ": reason: " in ln]
        raise _refused(codes[0] if codes else "decisions-check-failed", detail=reasons[0] if reasons else None)
    return [safe(line) for line in out.getvalue().splitlines() if line.strip()]


def _maturity(read: sp.SpecRead, repo: str) -> dict:
    agent_file, _ = plan_prepare._repo_files(repo, read.body)
    try:
        level, basis, entries = maturity_bars.resolve_level(read.body, agent_file)
    except maturity_bars.RenderError as err:
        raise _refused(err.reason_code, "repair the spec's Maturity section or the repository's CLAUDE.md")
    waived, notices = maturity_bars.find_waivers(read.body)
    return {"level": level, "basis": basis, "block": maturity_bars.render(level, basis, entries, waived, notices)}


def prepare(runner, args, out_dir: Path) -> Outcome:
    """Run every check and write the inputs file; the `inputs` or `refused` outcome, never raised."""
    try:
        return _decide(runner, args, out_dir)
    except Outcome as done:
        return done


def _decide(runner, args, out_dir: Path) -> Outcome:
    name = args.spec.removeprefix("spec/")
    kind = name.partition("/")[0]
    if "/" in name and kind in OTHER_KINDS:
        raise _refused("not-a-spec", detail=f"the id names a {kind} record")
    try:
        read = sp.read_spec(runner, name, args.vault)  # refuses an unsafe name before any lore call
    except Refusal as r:
        raise _refused(r.reason_code)
    if read.sidecar.get("kind") != "spec":
        raise _refused("not-a-spec", detail=f"the record is a {read.sidecar.get('kind')}")
    status = read.sidecar.get("status")
    if status != "draft":
        raise _refused("status-not-draft", detail=f"the spec's status is {status}")
    notes: list[str] = []
    _criterion_gate(runner, read.body, notes)
    ready_lines = _ready_gate(runner, read.body, notes)
    decision_lines = _decisions(read)
    maturity = _maturity(read, args.repo)
    doc = {
        "spec": read.name,
        "title": gather.sanitize_title(str(read.sidecar.get("title", read.name))),
        "revision": read.revision,
        "body": _lines(read.body),
        "notes": notes,
        "ready_lines": ready_lines,
        "decision_lines": decision_lines,
        "maturity": maturity,
    }
    path = out_dir / INPUTS_FILE
    sp.write_json_atomically(str(path), doc)
    return Outcome("inputs", f"inputs: {path}", *(f"note: {n}" for n in notes))


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--spec", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--vault")
    args = ap.parse_args(argv)
    if not Path(args.repo).is_dir():
        raise Refusal("--repo must be an existing directory", "invalid-arguments", 2)
    return args


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        out_dir = Path(args.dir)
        if not out_dir.is_dir():
            raise Refusal("--dir must be an existing directory", "invalid-arguments", 2)
        outcome = prepare(runner, args, out_dir)
    except Refusal as r:
        if r.exit_code == 2:
            return emit_refusal(PROG, r)
        outcome = _refused(r.reason_code)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome.name}")
    for line in outcome.lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
