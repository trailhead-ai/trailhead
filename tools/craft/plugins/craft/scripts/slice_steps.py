#!/usr/bin/env python3
"""Slice steps: the one script every script step of the slice step file names.

    slice_steps.py --repo R --run RUNID --step prepare|recheck|create|finish --spec S [--vault V]

The run engine runs a script step as `python <script> --repo R --run RUNID --step STEPNAME --spec SPEC [--vault V]`
and reads the `{"outcome": O}` JSON line that ends the script's stdout. This adapter maps that call onto the
slice scripts, which keep their own command lines, and prints the outcome line. `--vault` is the vault root the
run's events live in; it is used to find the run and is never passed on, because the slice scripts take a vault
by name and resolve the spec's vault themselves.

    prepare   runs slice_prepare.py over the run directory (`--dir`), passing the run's own `--repo` (the workspace
              root or lone checkout whose members' pull requests it reads). `forge` and `clock` are the seams it
              passes on for the pull request check. Outcomes: candidates, needs-check, adopt, complete, waiting,
              stopped, open-slice, pr-open, pr-closed, unshipped, refused. On unshipped the stored result's
              `parent` field names the slice parent the run ends on.
    recheck   first applies the follow-up checker's reply, when the check-entries attempt left one as `reply.md`
              in its attempt folder (found_work.py `verdicts`, then its `check` move under the `check-parent` the
              prepare step printed), then runs slice_prepare.py `--after-check`. The same outcomes as prepare
              but needs-check.
    create    runs slice_create.py `create` over the proposal.json of the latest propose attempt, passing the run's
              own `--repo` so the parent records the workspace member the spec's maturity stamp names. Outcomes:
              created, adopted, stale, refused.
    finish    runs slice_create.py `finish`. The result comes from where the run stopped: the no-proposal.json of
              the latest propose attempt when the proposer said no-proposal, else the prepare or recheck result.
              It passes the run's `--repo`, `forge` and `clock` on as prepare does, because certifying a
              complete result runs the same pull request check. Outcomes: finished, refused.
    rebuild   after the operator confirms at stop-pr-closed: reads the pull request state again and, only when the
              slice parent the stored prepare result names is still a done slice parent of this spec and its pull
              request (the stored repo and number) is still closed without merge, moves the parent to dropped with
              a note naming the pull request (repo and number, never a title) in the `craft/rebuild-note`
              annotation. The move carries the revision read with the parent (lore's `--base`), so a parent that changed
              since is refused `parent-changed`. `--base` guards the record body only, not its status or labels, so a
              status or label change made concurrently is not caught by it. A parent already dropped is adopted
              with no write. Outcomes: rebuilt,
              refused (the reason-code is pr-changed when the pull request is now open, merged or another one,
              branch-label-changed when the parent's craft/branch label is no longer the stored branch, not-a-done-
              slice-parent, the forge's or lore's own code otherwise). A refusal is stored in `prepare-result.json`,
              where the stop-blocked message reads it; a success stores nothing, so the step can run again.

The proposal is found through the run's own log, never a path a worker supplied: the latest propose step the log
shows, its last attempt with a report-outcome event, and that attempt's folder. Each script's own stdout is kept
in the run directory as JSON (`prepare-result.json`, `create-result.json`, `finish-result.json`, each `{step,
outcome, fields}` with every `key: value` line of the script's output grouped by key) so the stop message can
say what happened without running anything again. An outcome a step does not route, or a script that exits
non-zero, is a failed step: stderr gets `slice_steps.py: reason-code: <code>` and the exit is 2.

`open_run`, `latest_attempt`, `last_entered` and `read_result` are the helpers slice_render.py shares.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import events  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import parent_coverage  # noqa: E402
import run_dir  # noqa: E402
import ship_state  # noqa: E402
import slice_create  # noqa: E402
import slice_prepare  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402

PROG = "slice_steps.py"
STEPS = ("prepare", "recheck", "create", "finish", "rebuild")
PREPARE_OUTCOMES = ("candidates", "needs-check", "adopt", "complete", "waiting", "stopped", "open-slice", "pr-open",
                    "pr-closed", "unshipped", "refused")
CREATE_OUTCOMES = ("created", "adopted", "stale", "refused")
FINISH_OUTCOMES = ("finished", "refused")
PROPOSAL_FILE = "proposal.json"
NO_PROPOSAL_FILE = "no-proposal.json"
REPLY_FILE = "reply.md"
FINISH_REASON_FILE = "finish-reason.txt"
NO_PROPOSAL_RESULTS = ("complete", "waiting", "stopped")
NOTE_KEY = "craft/rebuild-note"
PARENT_RE = re.compile(r"task/[A-Za-z0-9][A-Za-z0-9._-]{0,199}")  # a task id of the safe-name shape
_FIELD_RE = re.compile(r"^([a-z][a-z-]*): ?(.*)$")


class StepFailed(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Run:
    """The run a slice step works in: its directory, its events and where the step and its workers stand."""

    def __init__(self, root: Path, state, runid: str):
        self.root, self.state, self.runid = Path(root), state, runid

    @property
    def spec(self) -> str:
        return self.state.opened["spec"]


def open_run(repo: str, runid: str, vault: str | None, *, env, git=run_dir._git, now=None, runner=None,
             hostname=None) -> Run:
    ctx = run_dir.Ctx(
        SimpleNamespace(vault=vault), git, env, now or (lambda: datetime.now(timezone.utc)), runner, hostname,
        lambda: secrets.token_hex(3),
    )
    try:
        _, root, state, _ = run_dir.read_run(ctx, repo, runid)
    except (run_dir.Refusal, events.EventRefused) as exc:
        raise StepFailed("run-unreadable", f"the run could not be read: {getattr(exc, 'code', 'refused')}") from None
    return Run(root, state, state.opened["runid"])


def _kind(event: dict) -> str:
    return event["type"].split(".")[-2]


def last_entered(run: Run, names: tuple[str, ...]) -> str | None:
    """The latest of the named steps the log shows entered, or None."""
    entered = [e for e in run.state.events if _kind(e) == "step-entered" and e["step"] in names]
    return max(entered, key=lambda e: e["seq"])["step"] if entered else None


def latest_attempt(run: Run, step: str) -> tuple[Path, str] | None:
    """(attempt folder, reported outcome) of the latest worker attempt at `step` whose report the log accepted."""
    entered = [e["seq"] for e in run.state.events if _kind(e) == "step-entered" and e["step"] == step]
    for seq in sorted(entered, reverse=True):
        reports = [e for e in run.state.events if _kind(e) == "report-outcome" and e["seq"] == seq
                   and e["branch"] == "worker"]
        if reports:
            last = max(reports, key=lambda e: e["attempt"])
            folder = run.root / run_dir.STEPS_DIR / f"{seq:04d}-{step}" / "worker" / f"attempt-{last['attempt']}"
            return folder, last["data"]["outcome"]
    return None


def _recorded_answers(run: Run) -> list[tuple[Path, str]]:
    """(file, the hash the run recorded for it) of every answer stored for an ask that came before the latest propose
    step, oldest first: the answers the engine hands the proposer as `answer_history`. Empty when there is none; a
    file that no longer hashes to its recorded value is refused `operator-answer-tampered`."""
    proposes = [e["seq"] for e in run.state.events if _kind(e) == "step-entered" and e["step"] == "propose"]
    if not proposes:
        return []
    answers = sorted(
        (e for e in run.state.events if _kind(e) == "operator-answer" and e["seq"] < max(proposes)),
        key=lambda e: (e["seq"], e.get("attempt", 0)),
    )
    found = []
    for data in (e["data"] for e in answers):
        path = (run.root / str(data.get("answerpath", ""))).resolve()
        if not (path.is_file() and (run.root.resolve() / "answers") in path.parents):
            continue
        try:
            held = events.short_hash(path.read_bytes())
        except OSError:
            continue
        if held != data.get("answersha"):
            raise StepFailed(
                "operator-answer-tampered", "a stored answer no longer matches the hash the run recorded"
            )
        found.append((path, held))
    return found


def recorded_answer_file(run: Run) -> Path | None:
    found = _recorded_answers(run)
    return found[-1][0] if found else None


def answer_argv(run: Run) -> list[str]:
    return [arg for path, held in _recorded_answers(run) for arg in ("--answer-file", str(path), "--answer-sha", held)]


def read_json(path: Path, code: str):
    try:
        return json.loads(run_dir.read_regular_text(path))
    except (OSError, ValueError):
        raise StepFailed(code, f"{path.name} is missing or is not JSON") from None


def read_result(run: Run, step: str) -> dict:
    return read_json(run.root / run_dir.result_file(step, run_dir.SLICE_RITUAL), "result-missing")


def _fields(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in text.split("\n"):
        m = _FIELD_RE.match(line)
        if m:
            out.setdefault(m.group(1), []).append(m.group(2))
    return out


def _call(main, argv: list[str], **kwargs) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv, **kwargs)
    return code, out.getvalue(), err.getvalue()


def _run_script(main, argv, allowed: tuple[str, ...], runner, what: str, **seams) -> tuple[str, dict]:
    code, out, err = _call(main, argv, runner=runner, **seams)
    if code != 0:
        raise StepFailed("script-failed", f"{what} could not run (exit {code})")
    first = out.splitlines()[0] if out.strip() else ""
    outcome = first.removeprefix("outcome: ") if first.startswith("outcome: ") else ""
    if outcome not in allowed:
        raise StepFailed("outcome-not-routed", f"{what} said {outcome[:40]!r}, which this step does not route")
    return outcome, _fields(out)


def _store(run: Run, step: str, outcome: str, fields: dict) -> None:
    path = str(run.root / run_dir.result_file(step, run_dir.SLICE_RITUAL))
    sp.write_json_atomically(path, {"step": step, "outcome": outcome, "fields": fields})


def _apply_verdicts(run: Run, runner, env) -> None:
    """Record the checker's verdicts on the entries it judged, when its reply is in the check attempt's folder.
    The writes go through the lore session of the operator's conversation, never a session named by the run.
    A move the writer refuses never stops the step: the entries stay as the refusal left them."""
    attempt = latest_attempt(run, "check-entries")
    if attempt is None or not (attempt[0] / REPLY_FILE).is_file():
        return
    reply = (attempt[0] / REPLY_FILE).read_text(encoding="utf-8", errors="replace")
    parent = (read_result(run, "prepare")["fields"].get("check-parent") or [None])[0]
    if not parent:
        return
    code, out, _ = _call(
        found_work.main,
        ["verdicts", "--items", str(run.root / "items.json"), "--open-entries", str(run.root / "open-entries.json"),
         "--session", "slice"],
        stdin=reply, runner=runner, env=env,
    )
    rows = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    if code not in (0, 2) or not rows:
        return
    doc = {"transition": "check", "parent": parent, "spec": f"spec/{run.spec}", "verdicts": rows}
    _call(found_work.main, ["entry", "--session", "slice"], stdin=json.dumps(doc), runner=runner, env=env)


def _prepare(run: Run, step: str, runner, env, repo: str, forge, clock) -> str:
    if step == "recheck":
        _apply_verdicts(run, runner, env)
    argv = [f"--spec={run.spec}", "--dir", str(run.root), "--run", run.runid, "--repo", repo]
    if step == "recheck":
        argv.append("--after-check")
    outcome, fields = _run_script(slice_prepare.main, argv, PREPARE_OUTCOMES, runner, "slice_prepare.py",
                                 forge=forge, clock=clock)
    _store(run, step, outcome, fields)
    return outcome


def rebuild_note(repo: str, number) -> str:
    return scrub_credential_shaped(f"pull request {repo}#{number} was closed without merge")


def _refuse_rebuild(run: Run, code: str, *lines: str) -> str:
    _store(run, "rebuild", "refused", _fields("\n".join((f"reason-code: {code}", *lines))))
    return "refused"


def _lore_code(stderr: str) -> str:
    codes = [ln.split("reason-code:", 1)[1].strip() for ln in stderr.splitlines() if "reason-code:" in ln]
    return codes[-1] if codes and re.fullmatch(r"[a-z][a-z0-9-]{0,60}", codes[-1]) else "lore-failed"


def _rebuild(run: Run, runner, repo: str, forge, clock) -> str:
    prepared = read_result(run, "prepare")
    fields = prepared["fields"]
    if prepared["outcome"] != "pr-closed":
        return _refuse_rebuild(run, "not-pr-closed")
    try:
        parent, branch, pull_repo, number = (fields[k][0] for k in ("parent", "branch", "repo", "number"))
        stored = ship_state.PullRef(pull_repo, int(number))
    except (KeyError, IndexError, ValueError):
        raise StepFailed("result-malformed", "the stored result lacks the pull request") from None
    try:
        read = sp.read_spec(runner, run.spec, None)
        if not PARENT_RE.fullmatch(parent):
            return _refuse_rebuild(run, "not-a-done-slice-parent")
        sidecar, _, revision, _ = sw.read_record(runner, read.vault, parent, "task-not-found", personal_only=False)
    except Refusal as r:
        return _refuse_rebuild(run, r.reason_code)
    if parent_coverage.is_slice_parent(sidecar, run.spec, ("dropped",)):
        return "rebuilt"
    if not parent_coverage.is_slice_parent(sidecar, run.spec, ("done",)):
        return _refuse_rebuild(run, "not-a-done-slice-parent")
    if gather._labels(sidecar).get(slice_prepare.BRANCH_LABEL) != branch:
        return _refuse_rebuild(run, "branch-label-changed", "remedy: the parent's craft/branch label is no longer the "
                                                            "branch the pull request was read for, so nothing was "
                                                            "dropped; slice again to see where it stands")
    now = ship_state.read_ship_states(
        repo, [(parent, branch)], forge or ship_state.run_gh, clock or time.monotonic)
    if now.refusal is not None:
        _store(run, "rebuild", "refused", _fields("\n".join(now.refusal.lines())))
        return "refused"
    if now.states.get(parent) != "closed" or now.pulls.get(parent) != stored:
        return _refuse_rebuild(
            run,
            "pr-changed",
            "remedy: the pull request is no longer the one closed without merge, so nothing was "
            "dropped; slice again to see where it stands",
        )
    done = runner(["record", "update", parent, "--vault", read.vault, "--base", revision, "--status", "dropped",
                   "--annotation", f"{NOTE_KEY}={rebuild_note(stored.repo, stored.number)}"])
    if done.returncode != 0:
        if "changed after you read it" in done.stderr:
            return _refuse_rebuild(run, "parent-changed", "remedy: the parent changed after the check, so nothing was "
                                                          "dropped; slice again to see where it stands")
        return _refuse_rebuild(run, _lore_code(done.stderr))
    return "rebuilt"


def _proposal(run: Run) -> Path:
    attempt = latest_attempt(run, "propose")
    path = attempt[0] / PROPOSAL_FILE if attempt else None
    if path is None or not path.is_file():
        raise StepFailed("no-proposal", "the log shows no accepted propose attempt that left a proposal.json")
    return path


def _create(run: Run, runner, repo: str) -> str:
    argv = ["create", f"--spec={run.spec}", "--proposal", str(_proposal(run)), "--dir", str(run.root), "--run",
            run.runid, "--repo", repo, *answer_argv(run)]
    outcome, fields = _run_script(slice_create.main, argv, CREATE_OUTCOMES, runner, "slice_create.py")
    _store(run, "create", outcome, fields)
    return outcome


def _one_line(text: str) -> str:
    return " ".join(str(text).split())[:slice_create.MAX_REASON_CHARS]


def finish_source(run: Run) -> tuple[str, str]:
    """(result, reason) the finish step records: what the proposer or the prepare step ended the run on."""
    came = last_entered(run, ("prepare", "recheck", "propose"))
    if came == "propose":
        attempt = latest_attempt(run, "propose")
        doc = read_json(attempt[0] / NO_PROPOSAL_FILE, "no-proposal-missing") if attempt else {}
        result, reason = doc.get("result"), doc.get("reason")
        if result not in NO_PROPOSAL_RESULTS or not isinstance(reason, str) or not reason.strip():
            raise StepFailed("no-proposal-malformed", "no-proposal.json needs result and reason")
        return result, _one_line(reason)
    prepared = read_result(run, came or "prepare")
    result = prepared["outcome"]
    if result not in NO_PROPOSAL_RESULTS:
        raise StepFailed("nothing-to-finish", f"the prepare step ended on {result}, which finish does not record")
    fields = prepared["fields"]
    reason = "; ".join(f"{k}: {', '.join(v)}" for k, v in fields.items() if k in ("reason-code", "entries-folded"))
    return result, _one_line(reason or result)


def _finish(run: Run, runner, repo: str, forge, clock) -> str:
    result, reason = finish_source(run)
    argv = ["finish", f"--spec={run.spec}", "--result", result, "--repo", repo]
    if result == "stopped":
        path = run.root / FINISH_REASON_FILE
        path.write_text(reason + "\n", encoding="utf-8")
        argv += ["--reason-file", str(path)]
    outcome, fields = _run_script(slice_create.main, argv, FINISH_OUTCOMES, runner, "slice_create.py",
                                 forge=forge, clock=clock)
    _store(run, "finish", outcome, fields)
    return outcome


def _parse(argv: list[str]):
    class _P(argparse.ArgumentParser):
        def error(self, message):
            raise StepFailed("usage", message)

    ap = _P(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--step", required=True, choices=STEPS)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--vault")
    return ap.parse_args(argv)


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None, forge=None,
         clock=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner, hostname=hostname)
        if run.spec != a.spec.removeprefix("spec/"):
            raise StepFailed("spec-mismatch", "the run was opened for a different spec")
        try:
            if a.step in ("prepare", "recheck"):
                outcome = _prepare(run, a.step, runner, env, a.repo, forge, clock)
            elif a.step == "rebuild":
                outcome = _rebuild(run, runner, a.repo, forge, clock)
            elif a.step == "create":
                outcome = _create(run, runner, a.repo)
            else:
                outcome = _finish(run, runner, a.repo, forge, clock)
        except Refusal as r:
            raise StepFailed(r.reason_code, "a slice script refused") from None
    except StepFailed as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: {failed.code}", file=sys.stderr)
        return 2
    print(f"{a.step}: {outcome}")
    print(json.dumps({"outcome": outcome}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
