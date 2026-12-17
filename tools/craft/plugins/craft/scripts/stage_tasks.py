#!/usr/bin/env python3
"""Stage tasks: claim one of a spec's stage tasks for a workspace, and list a stage's tasks with their states.

    stage_tasks.py claim --task T --workspace GROUP/SLUG
    stage_tasks.py list --spec S [--stage STAGE] [--parked-after-minutes N]

A stage's tasks are the tasks linked to spec `S` and labelled `craft/stage=<stage>` (lowercase, as the map-stage
skill writes them); `list` takes the spec's current stage from its `## Stage` section unless `--stage` names one.

**The claim is the only thing stored.** A worker claims a task by setting its `craft/claim` label to the workspace it
builds in: `<host>/<group>/<slug>`, where `<host>` is camp's self-declared host name for this machine (left out,
as `<group>/<slug>`, on a machine that declares none). A claim reads the task and refuses unless it is free or
released, so a second claim made after the first has landed is refused. Two claims racing between that read and the
write are not yet kept apart: lore's `--base` compares the body's revision only, and a label change leaves the body as
it was, so the later write replaces the earlier label (`stale` is refused only when the body itself changed). Across
hosts a claim races only through vault sync, and lore merges a record's labels as one field, so two hosts that claimed
the same task stop that vault's sync for a person to settle (`lore resolve`); the label the resolution keeps is the
claim, and the worker whose workspace it does not name has lost the task. Lore's `in-progress` status is not read
here: it stays set when a session dies.

**Every other state is worked out, never stored**, from the task's lore status and dependencies, the pull requests
linked to it (`related-urls` naming `https://github.com/<owner>/<repo>/pull/<n>`, as the build skill links them), and
the workspaces `camp list --all-hosts --all-groups --json` sees. In order, the first that holds:

    done        its status is `done`, or one of its pull requests merged
    in-review   one of its pull requests is open
    running     it is claimed, and the claimed workspace has a live session or was touched within the parked window
    parked      it is claimed, and the workspace exists but has had no session for longer than the parked window
                (default 120 minutes); the one state that needs the operator
    released    it is claimed, and the host holding the workspace answered without it: the workspace was removed
                without a merge, so the task is free to claim again
    waiting     a task it depends on is not done (a `dropped` dependency does not hold it back)
    free        its dependencies are done and nothing has claimed it
    unknown     something the answer rests on could not be read: a pull request gh could not answer for, or the
                claimed host (unreachable, not one this machine declares, or a declared host that now holds no
                workspace at all, since camp's listing has no row to show it answered). Never read as released or
                free, so a task is never claimed twice for want of an answer

A task whose status is `dropped` is left out of the list. Running is camp's view only: a live Outpost session in the
workspace is not consulted. Camp's session state is read from tmux, which a sandboxed caller cannot reach (camp
reports `unknown`); the parked window then rests on the workspace's last-touched time alone, which any git operation
that rewrites the worktrees' reflogs (a `git gc` in the main repository) moves to now for every workspace at once.

**Output.** `claim` exits 0 printing `outcome: claimed` and `claim: <label value>`. Exit 1 is a refusal, printing
`outcome: refused`, `reason-code: <code>` and, where there is one, `state: <state>` and `claim: <label value>`:

    already-claimed       the task is claimed by a workspace that is running or parked
    not-free              the task is waiting, in review, done or unknown
    workspace-not-found   camp on this machine holds no workspace GROUP/SLUG
    stale                 the task changed between the read and the write; nothing was written

`list` exits 0 printing one JSON object: `{"spec", "stage", "tasks": [{"task", "title", "state", "claim"}]}`, the
tasks sorted by name, `claim` null when unclaimed.

Exit 2 (stderr `stage_tasks.py: reason-code: ...`) is a script that could not run: `invalid-name`,
`invalid-arguments`, `task-not-found`, `task-ambiguous`, `spec-not-found`, `spec-has-no-stage`, `camp-unreadable`,
`lore-failed` and lore's own read failures, `internal-error`.

Other scripts call `stage_states(runner, spec, stage, camp=, gh=, now=)` for the `(task, title, state, claim)`
rows and `claim_task(runner, task, workspace, camp=, gh=, now=)` for the label value written; both raise
`Refusal` with the codes above.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import lore_read  # noqa: E402
import spec_stage  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "stage_tasks.py"
CLAIM_LABEL = "craft/claim"
STAGE_LABEL = "craft/stage"
DEFAULT_PARKED_AFTER_MINUTES = 120
CAMP_TIMEOUT_SECONDS = 60
GH_TIMEOUT_SECONDS = 30
SEARCH_PAGE = 200

DONE, IN_REVIEW, RUNNING, PARKED = "done", "in-review", "running", "parked"
RELEASED, WAITING, FREE, UNKNOWN = "released", "waiting", "free", "unknown"
CLAIMABLE = frozenset({FREE, RELEASED})

_PART_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_HOST_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
_PULL_RE = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/([0-9]+)")
_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def run_camp(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["camp", *argv], capture_output=True, text=True, timeout=CAMP_TIMEOUT_SECONDS,
                          stdin=subprocess.DEVNULL)  # fmt: skip


def run_gh(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *argv], capture_output=True, text=True, timeout=GH_TIMEOUT_SECONDS,
                          stdin=subprocess.DEVNULL)  # fmt: skip


def _call(fn, argv):
    try:
        return fn(argv)
    except (OSError, subprocess.SubprocessError):
        return None


# --- workspaces ------------------------------------------------------------------


class Workspaces:
    """What camp sees: this machine's declared name and every workspace on it and on the hosts it declares."""

    def __init__(self, camp):
        self.self_host = _self_host(camp)
        done = _call(camp, ["list", "--all-hosts", "--all-groups", "--json"])
        try:
            rows = json.loads(done.stdout) if done is not None and done.returncode == 0 else None
        except ValueError:
            rows = None
        if not isinstance(rows, list):
            raise Refusal("camp's workspace listing could not be read", "camp-unreadable", 2)
        self.rows: dict[tuple, dict] = {}
        self.answered = {self.self_host}
        self.failed: set = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            host = row.get("host")
            if row.get("ok") is False:
                self.failed.add(host)
                continue
            self.answered.add(host)
            self.rows[(host, row.get("group"), row.get("slug"))] = row

    def label_for(self, workspace: str) -> str:
        """The claim label naming GROUP/SLUG on this machine, refused when camp holds no such workspace here."""
        group, slug = workspace.split("/")
        if (self.self_host, group, slug) not in self.rows:
            raise Refusal(f"camp holds no workspace {workspace} on this machine", "workspace-not-found", 1)
        return f"{self.self_host}/{workspace}" if self.self_host else workspace

    def state(self, label: str, now: float, parked_after: float) -> str:
        parts = label.split("/")
        if len(parts) == 2:
            parts = [None, *parts]
        if len(parts) != 3 or not all(_PART_RE.fullmatch(p) for p in parts if p is not None):
            return UNKNOWN
        host, group, slug = parts
        if None in self.failed or host in self.failed or host not in self.answered:
            return UNKNOWN
        row = self.rows.get((host, group, slug))
        if row is None:
            return RELEASED
        if row.get("state") == "running":
            return RUNNING
        touched = _from_iso(row.get("last_touched"))
        if touched is not None and now - touched <= parked_after:
            return RUNNING
        return PARKED


def _self_host(camp) -> str | None:
    done = _call(camp, ["doctor", "--json"])
    try:
        checks = json.loads(done.stdout).get("checks") if done is not None else None
    except (ValueError, AttributeError):
        checks = None
    for check in checks if isinstance(checks, list) else []:
        if isinstance(check, dict) and check.get("check") == "host_name" and check.get("pass") is True:
            name = check.get("details")
            if name == "not declared":
                return None
            if isinstance(name, str) and _HOST_RE.fullmatch(name):
                return name
    raise Refusal("camp did not say which host this is", "camp-unreadable", 2)


def _from_iso(value) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, _ISO_FORMAT).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


# --- tasks -----------------------------------------------------------------------


class Tasks:
    """Task sidecars read through lore, and the states worked out from them, each read once per call."""

    def __init__(self, runner, gh):
        self.runner = runner
        self.gh = gh
        self._vaults = None
        self._sidecars: dict[str, tuple] = {}
        self._pulls: dict[str, str | None] = {}

    def vaults(self) -> list[str]:
        if self._vaults is None:
            try:
                self._vaults = lore_read.list_vaults(self.runner)
            except lore_read.LoreReadError as err:
                raise sw.refusal_from(err)
        return self._vaults

    def read(self, name: str) -> tuple[str, dict, str] | None:
        """(vault, sidecar, revision) of task/NAME, None when no vault holds it."""
        if name not in self._sidecars:
            found = []
            for vault in self.vaults():
                try:
                    sidecar = lore_read._show(self.runner, vault, f"task/{name}")
                except lore_read.LoreReadError as err:
                    raise sw.refusal_from(err)
                if sidecar is not None and sidecar.get("kind") == "task":
                    found.append(vault)
            if len(found) > 1:
                raise Refusal(f"task/{name} is held by {len(found)} vaults", "task-ambiguous", 2)
            if not found:
                self._sidecars[name] = None
            else:
                sidecar, _body, revision, _layer = sw.read_record(
                    self.runner, found[0], f"task/{name}", "task-not-found", personal_only=False
                )
                self._sidecars[name] = (found[0], sidecar, revision)
        return self._sidecars[name]

    def pulls(self, sidecar: dict) -> str | None:
        """`merged`, `open` or `none` for the task's linked pull requests; None when one could not be read."""
        states = set()
        urls = sidecar.get("related-urls")
        for url in urls if isinstance(urls, list) else []:
            m = _PULL_RE.fullmatch(url) if isinstance(url, str) else None
            if m is None:
                continue
            if url not in self._pulls:
                self._pulls[url] = self._pull_state(*m.groups())
            states.add(self._pulls[url])
        if None in states:
            return None
        return "merged" if "MERGED" in states else "open" if "OPEN" in states else "none"

    def _pull_state(self, owner: str, repo: str, number: str) -> str | None:
        done = _call(self.gh, ["pr", "view", number, "--repo", f"github.com/{owner}/{repo}", "--json", "state"])
        try:
            state = json.loads(done.stdout).get("state") if done is not None and done.returncode == 0 else None
        except (ValueError, AttributeError):
            state = None
        return state if state in ("OPEN", "MERGED", "CLOSED") else None

    def is_done(self, sidecar: dict) -> bool | None:
        if sidecar.get("status") == "done":
            return True
        pulls = self.pulls(sidecar)
        return None if pulls is None else pulls == "merged"

    def state(self, sidecar: dict, workspaces: Workspaces, now: float, parked_after: float) -> str:
        if sidecar.get("status") == "done":
            return DONE
        pulls = self.pulls(sidecar)
        if pulls is None:
            return UNKNOWN
        if pulls == "merged":
            return DONE
        if pulls == "open":
            return IN_REVIEW
        claim = lore_read._labels(sidecar).get(CLAIM_LABEL)
        if isinstance(claim, str) and claim:
            return workspaces.state(claim, now, parked_after)
        deps = sidecar.get("depends-on")
        for dep in deps if isinstance(deps, list) else []:
            read = self.read(dep) if isinstance(dep, str) and lore_read._shape_ok(dep) else None
            if read is None:
                return WAITING
            if read[1].get("status") == "dropped":
                continue
            done = self.is_done(read[1])
            if done is None:
                return UNKNOWN
            if not done:
                return WAITING
        return FREE


# --- the commands ----------------------------------------------------------------


def claim_task(runner, task: str, workspace: str, *, camp=run_camp, gh=run_gh, now=time.time,
               parked_after_minutes: int = DEFAULT_PARKED_AFTER_MINUTES) -> str:  # fmt: skip
    """Claim task/TASK for GROUP/SLUG on this machine; returns the label value written."""
    _check_workspace(workspace)
    tasks = Tasks(runner, gh)
    read = tasks.read(task)
    if read is None:
        raise Refusal(f"task/{task} was not found in any vault", "task-not-found", 2)
    vault, sidecar, revision = read
    workspaces = Workspaces(camp)
    label = workspaces.label_for(workspace)
    state = tasks.state(sidecar, workspaces, now(), parked_after_minutes * 60)
    if state not in CLAIMABLE:
        held = lore_read._labels(sidecar).get(CLAIM_LABEL)
        code = "already-claimed" if state in (RUNNING, PARKED) else "not-free"
        raise _ClaimRefused(f"task/{task} is {state}", code, state, held if isinstance(held, str) else None)
    argv = [*sw.update_argv(f"task/{task}", vault, revision), "--label", f"{CLAIM_LABEL}={label}"]
    done = _call(lambda a: runner(a, stdin=None), argv)
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        if sw.revision_changed(runner, vault, f"task/{task}", revision, "task-not-found"):
            raise Refusal(f"task/{task} changed after it was read, so nothing was written", "stale", 1)
        raise Refusal(f"lore could not set the {CLAIM_LABEL} label of task/{task}", "lore-failed", 2)
    return label


class _ClaimRefused(Refusal):
    def __init__(self, message, code, state, claim):
        super().__init__(message, code, 1)
        self.state = state
        self.claim = claim


def stage_states(runner, spec: str, stage: str | None = None, *, camp=run_camp, gh=run_gh, now=time.time,
                 parked_after_minutes: int = DEFAULT_PARKED_AFTER_MINUTES) -> tuple[str, list[dict]]:  # fmt: skip
    """(stage, rows) for the spec's stage tasks, each row {task, title, state, claim}, sorted by task name."""
    if stage is None:
        stage = _current_stage(runner, spec)
    tasks = Tasks(runner, gh)
    names = _stage_task_names(runner, spec, stage)
    workspaces = _Lazy(lambda: Workspaces(camp))
    at = now()
    rows = []
    for name in sorted(names):
        read = tasks.read(name)
        if read is None or read[1].get("status") == "dropped":
            continue
        sidecar = read[1]
        claim = lore_read._labels(sidecar).get(CLAIM_LABEL)
        rows.append({
            "task": name,
            "title": sidecar.get("title"),
            "state": tasks.state(sidecar, workspaces, at, parked_after_minutes * 60),
            "claim": claim if isinstance(claim, str) and claim else None,
        })  # fmt: skip
    return stage, rows


class _Lazy:
    """Workspaces read from camp only when a claimed task first needs them, so listing an unclaimed stage needs no
    camp."""

    def __init__(self, make):
        self._make = make
        self._value = None

    def state(self, *args):
        if self._value is None:
            self._value = self._make()
        return self._value.state(*args)


def _current_stage(runner, spec: str) -> str:
    try:
        vault, _sidecar = lore_read.resolve_spec(runner, spec)
    except lore_read.LoreReadError as err:
        raise sw.refusal_from(err)
    body = sw.read_record(runner, vault, f"spec/{spec}", "spec-not-found", personal_only=False)[1]
    try:
        current = spec_stage.read_stage(body or "")
    except spec_stage.StageError:
        current = None
    if current is None:
        raise Refusal(f"spec/{spec} has no readable Stage section; name the stage with --stage", "spec-has-no-stage", 2)
    return current.current


def _stage_task_names(runner, spec: str, stage: str) -> set[str]:
    query = f"kind:task and related-spec:{spec} and label.{STAGE_LABEL.replace('/', '.')}:{stage}"
    names: set[str] = set()
    offset = 0
    while True:
        argv = ["search", "--json", "--limit", str(SEARCH_PAGE), "--offset", str(offset), query]
        try:
            doc = lore_read._call_json(runner, argv)
        except lore_read.LoreReadError as err:
            raise sw.refusal_from(err)
        hits = doc.get("hits") if isinstance(doc, dict) else None
        if not isinstance(hits, list):
            raise Refusal("lore search answered in a shape that cannot be read", "lore-failed", 2)
        for hit in hits:
            name = Path(str(hit.get("id", ""))).name if isinstance(hit, dict) else ""
            if hit.get("kind") == "task" and lore_read._shape_ok(name):
                names.add(name)
        offset += len(hits)
        if not hits or offset >= int(doc.get("total") or 0):
            return names


def _check_workspace(workspace: str) -> None:
    parts = workspace.split("/")
    if len(parts) != 2 or not all(_PART_RE.fullmatch(p) for p in parts):
        raise Refusal("the workspace is not GROUP/SLUG", "invalid-name", 2)


def _bare(name: str) -> str:
    name = name.removeprefix("task/").removeprefix("spec/")
    sw.check_names(name)
    return name


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=(__doc__ or "").splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    claim = sub.add_parser("claim")
    claim.add_argument("--task", required=True)
    claim.add_argument("--workspace", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--spec", required=True)
    listing.add_argument("--stage", choices=spec_stage.STAGES)
    for p in (claim, listing):
        p.add_argument("--parked-after-minutes", type=int, default=DEFAULT_PARKED_AFTER_MINUTES)
    return ap.parse_args(argv)


def main(argv: list[str], runner=None, *, camp=None, gh=None, now=None) -> int:
    runner = runner or lore_read.lore_runner
    seams = {"camp": camp or run_camp, "gh": gh or run_gh, "now": now or time.time}
    try:
        args = _parse(argv)
        if args.parked_after_minutes < 0:
            raise Refusal("--parked-after-minutes cannot be negative", "invalid-arguments", 2)
        if args.command == "list":
            spec = _bare(args.spec)
            stage, rows = stage_states(runner, spec, args.stage, parked_after_minutes=args.parked_after_minutes,
                                       **seams)  # fmt: skip
            print(json.dumps({"spec": spec, "stage": stage, "tasks": rows}))
            return 0
        try:
            label = claim_task(runner, _bare(args.task), args.workspace,
                               parked_after_minutes=args.parked_after_minutes, **seams)  # fmt: skip
        except Refusal as r:
            if r.exit_code == 2:
                raise
            print("outcome: refused")
            print(f"reason-code: {r.reason_code}")
            if isinstance(r, _ClaimRefused):
                print(f"state: {r.state}")
                if r.claim:
                    print(f"claim: {r.claim}")
            return 1
    except Refusal as r:
        return emit_refusal(PROG, r)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print("outcome: claimed")
    print(f"claim: {label}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
