#!/usr/bin/env python3
"""Check-run resolver: picks the spec a check run takes and prints the command that opens the run.

    check_run_resolve.py [--spec NAME] [--repo DIR] [--vault DIR]

`--repo` (default: the current directory) and `--vault` (the events vault) are handed to every run_dir.py
command the resolver runs and appear in every command it prints. The run is never opened here: the
session runs the `session-runs:` command unchanged.

Which spec. A named `--spec` (a leading `spec/` is stripped) is taken as it is, after the safe-name shape
check and a lore read that finds it in exactly one vault. With no name, the spec of the workspace is taken:
the one spec named by the open slice, plan or execute runs in this workspace (a slice run's spec is the
spec; a plan or execute run is keyed on a parent task, whose related spec it is). Two different specs, or
none, mean no association. With no association, the one spec with pending checks is taken; several are each
named with their count and nothing starts; none says so in one line. Set-aside criteria are not pending
checks.

Never resumed. Once a spec is taken, every check run (`RITUAL`) still open on it that this host holds is
closed through `run_dir.py close --outcome abandoned`, whatever state it was left in; a close refused
because the run is already closed counts as closed. The open runs are read only through run_dir's own
`status --json` listing. A check run held by another host stops the start: nothing is closed.

Output lines on stdout (a prefix is the whole contract; the text after it is for the operator):
    spec: <vault>/<name> (<n> pending check(s)) - <why it was taken>
    closed: check run <id> on <name> (abandoned); its skipped checks are asked again in the new run, ...
    session-runs: <the open command, one shell line>   the session runs this unchanged
    run-id: <the id is the one that command prints on its `run:` line; pass it as --run <id> ...>
    operator-only: <command>   only the operator runs this; the session never does
    held-elsewhere: ...        a check run is held by another host
    <spec>: <n> pending check(s)   one line per spec when several wait
    nothing is waiting         the one line when no spec has a pending check
Exit codes: 0 a spec is taken and the open command is printed; 3 nothing was started and the output says
why (several specs wait, none waits, or a check run is held by another host); 2 a refusal, on stderr as
`check_run_resolve.py: reason:`, `reason-code:` and `next:` lines. A close run_dir refuses is passed on: its
own reason, code and next step, and for a log-gap an `operator-only:` acknowledge command carrying the old
run's id.

Every spec, vault and run name that enters a printed command passes its safe-name shape; text quoted from
run_dir or the manifest (reasons, holder names) is cleaned of control characters and credential spans.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import check_run  # noqa: E402
import checklist_gather  # noqa: E402
import events  # noqa: E402
import run_dir  # noqa: E402
from followup_gather import _shape_ok, lore_runner, sanitize_text  # noqa: E402

PROG = "check_run_resolve.py"
RITUAL = "check-run"
ASSOCIATING_RITUALS = ("slice", "plan", "execute")
TASK_KEYED_RITUALS = ("plan", "execute")

SESSION_RUNS = "session-runs: "
OPERATOR_ONLY = "operator-only: "
RUN_ID_NOTE = "run-id: "
SPEC_LINE = "spec: "
CLOSED_LINE = "closed: "
HELD_ELSEWHERE_LINE = "held-elsewhere: "
NOTHING_WAITING = "nothing is waiting"

EXIT_OPEN = 0
EXIT_REFUSED = 2
EXIT_NOT_STARTED = 3

QUOTED_MAX = 200
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_GAP_RE = re.compile(r"(\S+):(\d+) \(")


class Refusal(Exception):
    def __init__(self, reason: str, code: str, next_step: str, extra: tuple = ()):
        super().__init__(reason)
        self.reason, self.code, self.next_step, self.extra = reason, code, next_step, extra


def _quoted(text) -> str:
    """Text quoted from run_dir or a manifest, on one line without control characters or credentials."""
    return sanitize_text(" ".join(_CONTROL_RE.sub(" ", str(text)).split()), QUOTED_MAX)


def _safe(name, what: str) -> str:
    if not isinstance(name, str) or not _shape_ok(name) or not events.NAME_RE.fullmatch(name):
        raise Refusal(f"the {what} {_quoted(name)[:60]!r} is not a safe name", "unsafe-name",
                      f"use a {what} made of letters, digits, dots, dashes and underscores")
    return name


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class Ctx:
    def __init__(self, repo: str, vault: str | None, runner, env):
        self.repo = os.path.abspath(repo)
        if _CONTROL_RE.search(self.repo):
            raise Refusal("the repository path holds a control character", "unsafe-name",
                          "run it from a directory whose path holds none")
        self.vault, self.runner, self.env = vault, runner, env
        self.script = str(Path(run_dir.__file__).resolve())

    def pass_through(self, repo: bool = True) -> list[str]:
        out = ["--repo", self.repo] if repo else []
        return [*out, *(["--vault", self.vault] if self.vault else [])]

    def command(self, *args: str, repo: bool = True) -> str:
        return shlex.join([sys.executable, self.script, *args, *self.pass_through(repo)])

    def run_dir(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_dir.main([*args, *self.pass_through()], env=self.env)
        return code, out.getvalue(), err.getvalue()


def _refusal_lines(err: str) -> tuple[str, str, str]:
    """(reason, reason-code, next) from run_dir's stderr, each cleaned."""
    found = {}
    for key in ("reason", "reason-code", "next"):
        prefix = f"{run_dir.PROG}: {key}: "
        found[key] = next((ln[len(prefix):] for ln in err.splitlines() if ln.startswith(prefix)), "")
    return _quoted(found["reason"]), _quoted(found["reason-code"]), _quoted(found["next"])


def _open_runs(ctx: Ctx) -> list[dict]:
    code, out, err = ctx.run_dir("status", "--json")
    if code != 0:
        reason, rcode, nxt = _refusal_lines(err)
        raise Refusal(reason or "run_dir could not list the open runs", rcode or "listing-failed",
                      nxt or "see the reason above")
    try:
        runs = json.loads(out)["open_runs"]
    except (ValueError, KeyError, TypeError):
        raise Refusal("run_dir's open-run listing could not be read", "listing-failed",
                      "run run_dir.py status --json and report what it prints") from None
    return [r for r in runs if isinstance(r, dict) and isinstance(r.get("run"), str)
            and events.RUNID_RE.fullmatch(r["run"])]


def _gather_failed(err: checklist_gather.GatherFailed) -> Refusal:
    return Refusal(f"lore could not give the specs ({err.reason})", err.reason,
                   "name the spec with --spec, or check that lore is installed and its vaults are configured")


def _task_specs(ctx: Ctx, task: str) -> set[str]:
    """The specs a parent task is related to, read from every configured vault that holds it."""
    if not _shape_ok(task):
        return set()
    specs: set[str] = set()
    for vault, _ in checklist_gather._vaults(ctx.runner):
        if not _shape_ok(vault):
            continue
        doc = checklist_gather._json_object(
            checklist_gather._lore(ctx.runner, ["record", "show", "--json", "--vault", vault, f"task/{task}"])
        )
        sidecar = doc.get("sidecar") if doc else None
        related = sidecar.get("related") if isinstance(sidecar, dict) else None
        linked = related.get("spec") if isinstance(related, dict) else None
        for value in linked if isinstance(linked, list) else ():
            name = value.removeprefix("spec/") if isinstance(value, str) else ""
            if name and _shape_ok(name) and events.NAME_RE.fullmatch(name):
                specs.add(name)
    return specs


def _association(ctx: Ctx, runs: list[dict]) -> tuple[str, dict] | None:
    """(spec, the run that names it) when the open slice, plan and execute runs agree on exactly one spec."""
    named: dict[str, dict] = {}
    for r in runs:
        ritual, value = r.get("ritual"), r.get("spec")
        if ritual not in ASSOCIATING_RITUALS or not isinstance(value, str):
            continue
        specs = _task_specs(ctx, value) if ritual in TASK_KEYED_RITUALS else {value}
        for spec in specs:
            named.setdefault(spec, r)
    if len(named) != 1:
        return None
    (spec, run), = named.items()
    return spec, run


def _pending_by_spec(ctx: Ctx) -> tuple[dict, set]:
    rows, unreadable = checklist_gather.gather(ctx.runner)
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        if row.entry.kind == check_run.PENDING_CHECK:
            counts[(row.vault, row.spec)] = counts.get((row.vault, row.spec), 0) + 1
    return counts, unreadable


def _taken_line(label: str, pending: int, why: str) -> str:
    return f"{SPEC_LINE}{label} ({_plural(pending, 'pending check', 'pending checks')}) - {why}"


def _read_spec(ctx: Ctx, name: str, why: str) -> tuple[str, str, int]:
    """(bare name, `vault/name` label, pending count) of a spec read in exactly one vault."""
    name = name.removeprefix("spec/")
    _safe(name, "spec name")
    try:
        rows, _, label = checklist_gather.gather_spec(ctx.runner, name)
    except checklist_gather.GatherFailed as err:
        refusal = _gather_failed(err)
        raise Refusal(f"{refusal.reason}; the spec was taken because {why}", refusal.code, refusal.next_step) from None
    return name, label, sum(1 for r in rows if r.entry.kind == check_run.PENDING_CHECK)


def _is_check_run_of(run: dict, spec: str) -> bool:
    return run.get("ritual") == RITUAL and run.get("spec") == spec


def _held_elsewhere(ctx: Ctx, spec: str, mine: list[dict]) -> list[str]:
    lines = []
    for r in mine:
        holder = _quoted(r.get("holder") or "an unreadable host")
        lines.append(
            f"{HELD_ELSEWHERE_LINE}check run {r['run']} on {spec} is held by {holder}; nothing was closed and "
            f"no run was started"
        )
        close = ctx.command("close", "--run", r["run"], "--outcome", "abandoned", repo=False)
        lines.append(f"only the operator runs the next line, on {holder} from the workspace's checkout, to close it")
        lines.append(f"{OPERATOR_ONLY}{close}")
    return lines


def _close(ctx: Ctx, spec: str, run_id: str) -> str:
    code, _, err = ctx.run_dir("close", "--run", run_id, "--outcome", "abandoned")
    reason, rcode, nxt = _refusal_lines(err)
    if code != 0 and rcode != "run-closed":
        extra: tuple = ()
        gap = _GAP_RE.search(reason) if rcode == "log-gap" else None
        if gap and events.PATH_RE.fullmatch(gap.group(1)):
            ack = ctx.command("acknowledge", "--run", run_id, "--file", gap.group(1), "--line", gap.group(2))
            extra = ("only the operator runs the next line, to clear the damaged line; the session never does",
                     f"{OPERATOR_ONLY}{ack}")
        raise Refusal(
            f"{reason} (closing check run {run_id} on {spec}; it is still open and nothing was opened)",
            rcode or "close-failed", nxt or "see the reason above", extra,
        )
    return (
        f"{CLOSED_LINE}check run {run_id} on {spec} (abandoned); its skipped checks are asked again in the new "
        f"run, and its saved answers stay saved"
    )


def _resolve_taken(ctx: Ctx, name: str, label: str, pending: int, why: str, out: list[str]) -> int:
    runs = _open_runs(ctx)
    mine = [r for r in runs if _is_check_run_of(r, name)]
    out.append(_taken_line(label, pending, why))
    elsewhere = [r for r in mine if not r.get("held_here")]
    if elsewhere:
        out.extend(_held_elsewhere(ctx, name, elsewhere))
        return EXIT_NOT_STARTED
    for r in mine:
        out.append(_close(ctx, name, r["run"]))
    out.append(f"{SESSION_RUNS}{ctx.command('open', '--spec', name, '--ritual', RITUAL)}")
    out.append(
        f"{RUN_ID_NOTE}the run's id is the one that command prints on its `run:` line; pass it as --run <id> to "
        f"every engine command, so another run open beside it (a plan run on the same spec) is never taken for "
        f"the check run"
    )
    return EXIT_OPEN


def _resolve(ctx: Ctx, named: str | None, out: list[str]) -> int:
    if named is not None:
        name, label, pending = _read_spec(ctx, named, "you named it")
        return _resolve_taken(ctx, name, label, pending, "you named it", out)
    assoc = _association(ctx, _open_runs(ctx))
    if assoc is not None:
        spec, run = assoc
        why = f"the open {run['ritual']} run {run['run']} in this workspace is on it"
        name, label, pending = _read_spec(ctx, spec, why)
        return _resolve_taken(ctx, name, label, pending, why, out)
    counts, unreadable = _pending_by_spec(ctx)
    waiting = sorted(counts)
    if len(waiting) == 1:
        vault, spec = waiting[0]
        return _resolve_taken(ctx, spec, f"{vault}/{spec}", counts[waiting[0]],
                              "it is the only spec with pending checks", out)
    if not waiting:
        out.append(NOTHING_WAITING)
    else:
        out.append("several specs have pending checks and none was taken; name one to start its run:")
        for vault, spec in waiting:
            out.append(f"{spec}: {_plural(counts[(vault, spec)], 'pending check', 'pending checks')} "
                       f"(in {vault}) - {ctx.command_for_spec(spec)}")
    for label, reason in sorted(unreadable):
        out.append(f"could not read: {label} ({checklist_gather.REASONS.get(reason, reason)})")
    return EXIT_NOT_STARTED


def _command_for_spec(self: Ctx, spec: str) -> str:
    return shlex.join([sys.executable, str(Path(__file__).resolve()), "--spec", spec,
                       *self.pass_through()])


Ctx.command_for_spec = _command_for_spec


def _refuse(r: Refusal) -> int:
    print(f"{PROG}: reason: {r.reason}", file=sys.stderr)
    print(f"{PROG}: reason-code: {r.code}", file=sys.stderr)
    print(f"{PROG}: next: {r.next_step}", file=sys.stderr)
    for line in r.extra:
        print(line, file=sys.stderr)
    return EXIT_REFUSED


def main(argv=None, *, runner=None, env=None) -> int:
    parser = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    parser.add_argument("--spec")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--vault")
    out: list[str] = []
    try:
        try:
            args = parser.parse_args(sys.argv[1:] if argv is None else argv)
        except (argparse.ArgumentError, SystemExit):
            raise Refusal("bad arguments", "usage", "pass at most --spec NAME, --repo DIR and --vault DIR") from None
        named = None
        if args.spec is not None:
            named = args.spec
        ctx = Ctx(args.repo, args.vault, runner or lore_runner, os.environ if env is None else env)
        code = _resolve(ctx, named, out)
    except Refusal as r:
        for line in out:
            print(line)
        return _refuse(r)
    except checklist_gather.GatherFailed as err:
        for line in out:
            print(line)
        return _refuse(_gather_failed(err))
    for line in out:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
