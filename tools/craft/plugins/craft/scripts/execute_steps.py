#!/usr/bin/env python3
"""Execute steps: the one script every script step of the execute step file names.

    execute_steps.py --repo R --run RUNID --step entry|preflight|claim --spec PARENT [--vault V] [--base REF]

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

    preflight   the workspace preflight, read-only: nothing is fetched into a branch, rebased or committed. `R` is a
                camp workspace root (a manifest.json listing member checkouts directly inside it) or a repository;
                a repository inside a workspace is checked with every member of that workspace. For each member
                (or the one repository) it validates the checked-out branch and the base against
                `^[A-Za-z0-9._/-]+$`, refreshes the base (`git fetch <remote>` when the base is `<remote>/<ref>`
                and the remote exists), and reads drift: in a workspace through one `camp status --json` from the
                workspace root (the `camp` collaborator, injectable), in vanilla usage through
                `git rev-list --count HEAD..<base>` and `%(upstream:track)` (only `[gone]` counts). The base is
                the member's own `base` in camp's report, else `--base`, else `origin/main`. A fetch that fails
                with a base that still resolves is judged on the cached ref and its repo line says `fetch-failed`.
                On the parent-with-children shape it also checks the `craft/design-doc` label (a doc in a member
                is `<member>/docs/design/<file>`; the first segment must be a manifest member) is a file that is
                tracked and unchanged, and lists the spec changes the slice has not adapted to as a `notice`
                (which never changes the outcome). When the entry step's result is `resume`, a target repository
                with uncommitted tracked edits is refused.
                Outcomes:
                clear       every repo passes. Fields `repo` (one line per repo: `<name> behind=N upstream=ok|gone
                            [fetch-failed]`, or `<name> <finding>`), `target` (the real path of the repository the
                            run builds in: the design doc's member at a workspace root, the one member of a
                            one-member workspace, the repository itself; absent when a workspace names no doc and
                            has several members), `design-doc` (when checked), `notice`.
                refused     the same fields plus one `reason-code` per distinct finding and a `remedy` line per
                            finding. A branch behind its base is never rebased here.

    claim       cuts the task branch, loads the lessons once for the run and claims the plan before any worker
                starts. It needs the entry outcome (`ready`, `standalone` or `resume`) and a `clear` preflight in the
                run directory, else it is a failed step (`entry-missing`, `preflight-missing`, `preflight-not-clear`)
                and nothing is written. The target repository is the preflight's `target`; a workspace root whose
                preflight named none (several members and no design doc) returns `needs-target`, which the step file
                routes to an ask step: the operator's latest `free` answer for that ask, read through the log and
                checked against its hash, must name one member the workspace manifest lists directly under the root (the
                preflight has already refused a member whose name is not of safe shape), which is then the run's
                `target`; any other answer returns `needs-target`
                again with `reason-code: member-unknown`. Fresh run (the parent carries no `craft/branch` label):
                validates the branch name (the task's bare name) and the base (`--base`, else the member's own base
                in camp's report, else `origin/main`) against `^[A-Za-z0-9._/-]+$`, fetches the base's remote,
                refuses what the cut would clobber (uncommitted tracked edits, a branch of that name locally or on
                the remote, a detached head on a plan with a `craft/design-doc` label, a design-doc commit that
                touches other files), cuts `git switch -c <name> <base>`, carries the design-doc commits with
                `cherry-pick -S` (a failed pick is aborted and the cut undone), then claims the parent in one
                `lore record update` writing `--status in-progress` and `craft/branch=<name>` together. A failed
                claim write undoes the cut. Resumed run (`resume`): no write; the record must still carry the
                `craft/branch` label, the branch must exist and its tree be clean, and the target repository is
                switched to it. Either way the lessons are loaded after the claim: the executor lessons through
                `lore search 'kind:lesson label.craft.dispatch-lesson:executor' --limit 20` in its default render,
                the test-value lessons through `test_value.py lessons load` (it prints a `lessons-loaded:` line only on a zero
                exit, so an exit without one is recorded as `failed`). A refusal here is an outcome, so the
                record and the repository are as they were.
                Outcomes:
                claimed       fields `target`, `branch`, `base`, then the lesson fields.
                resumed       fields `target`, `branch`, then the lesson fields.
                needs-target  fields `members` (the manifest members to choose from), and `reason-code`
                              `member-unknown` plus a `remedy` after an answer that names none.
                refused       `reason-code` and `remedy`, plus `target`, `branch` and `base` when known.
                Lesson fields, carried by `claimed` and `resumed` for the task loop to forward into executor
                dispatches: `executor-lessons` (`loaded`, `empty` or `error`; a lore error is never recorded as
                zero), `executor-lessons-count`, `executor-lessons-file` (the verbatim default render, already
                fenced by lore; absent unless loaded), `test-value-lessons` (the count `lessons load` printed, or
                `failed` for a non-zero exit), `test-value-reason` (the reason code it printed beside the zero:
                `off`, `no-origin` or `lore-failed`) and `test-value-lessons-file` (its whole stdout, fenced by the
                loader; absent when it loaded none).

REASON_CODES names every reason-code a refusal can carry; the step file routes the outcome, and a stop says the
reason. A script that could not run, or a run opened for another parent, is a failed step: stderr gets
`execute_steps.py: reason-code: <code>` and the exit is 2.

The script's own stdout is kept in the run directory as JSON (`entry-result.json`, `preflight-result.json` or `claim-result.json`: `{step, outcome, fields}`).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import execute_claim  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import gap_task  # noqa: E402
import plan_steps  # noqa: E402
import plan_write  # noqa: E402
import run_dir  # noqa: E402
import slice_steps  # noqa: E402
import spec_adapt  # noqa: E402
import spec_parts as sp  # noqa: E402
import test_value  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

PROG = "execute_steps.py"
OUTCOMES = {
    "entry": ("refused", "ready", "resume", "standalone"),
    "preflight": ("refused", "clear"),
    "claim": ("refused", "claimed", "resumed", "needs-target"),
}
REASON_CODES = {
    "entry": (
        "invalid-argument", "record-unresolved", "sub-plan-root", "ambiguous-parent-edge", "slice-has-no-children",
        "dependency-unfinished", "push-failed", "plan-awaiting-approval", "plan-council-pending", "blocked",
        "already-built", "closed", "branch-label-mismatch",
    ),
    "preflight": (
        "invalid-ref", "detached-head", "base-unresolvable", "member-missing", "base-behind", "upstream-gone",
        "design-doc-invalid", "design-doc-missing", "design-doc-untracked", "design-doc-modified", "tree-dirty",
    ),
    "claim": (
        "invalid-ref", "fetch-failed", "tree-dirty", "branch-taken", "branch-missing", "branch-label-mismatch",
        "detached-head", "design-doc-commit-mixed", "cut-failed", "cherry-pick-failed", "claim-write-failed",
        "member-unknown",
    ),
}
RESULT_FILES = {"entry": "entry-result.json", "preflight": "preflight-result.json", "claim": "claim-result.json"}
DESIGN_LABEL = "craft/design-doc"
DEFAULT_BASE = "origin/main"
SAFE_REF = re.compile(r"^[A-Za-z0-9._/-]+$")
SAFE_MEMBER = re.compile(r"^[A-Za-z0-9._-]+$")
TARGET_STEP = "target"
EXECUTOR_LESSON_QUERY = "kind:lesson label.craft.dispatch-lesson:executor"
EXECUTOR_LESSON_LIMIT = "20"
SEARCH_COUNT = re.compile(r"^([0-9]{1,9}) results?$")
GIT_TIMEOUT = 60
CAMP_TIMEOUT = 120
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


PREFLIGHT_REMEDIES = {
    "invalid-ref": "fix the branch name, the base, or the member name by hand, then run execute again",
    "detached-head": "check out the branch to build on, then run execute again",
    "base-unresolvable": "the base ref does not resolve; fix the base (or fetch it) by hand, then run execute again",
    "member-missing": "the member's worktree directory is missing; restore it, then run execute again",
    "upstream-gone": "the remote branch was deleted; once that is confirmed intended, `git branch --unset-upstream` "
                     "in the repo clears it (a rebase does not)",
    "design-doc-invalid": "fix the craft/design-doc label by hand, then run execute again",
    "design-doc-missing": "the design doc the label names is not there; commit it by hand, then run execute again",
    "design-doc-untracked": "commit it by hand (plan's write step owns that commit and a written plan is not re-run)",
    "design-doc-modified": "commit it by hand (plan's write step owns that commit and a written plan is not re-run)",
    "tree-dirty": "inspect the uncommitted edits a half-built task left, then commit or discard them by hand",
}
CLAIM_REMEDIES = {
    "invalid-ref": "fix the branch name or the base by hand, then run execute again",
    "fetch-failed": "the base's remote could not be fetched; fix the remote, then run execute again",
    "tree-dirty": "commit or discard the uncommitted edits to tracked files by hand, then run execute again",
    "branch-taken": "a branch of that name is left from an earlier run; delete or reuse it by hand, then run execute again",
    "branch-missing": "the craft/branch label names a branch this repository does not have; restore it or fix the "
                      "label by hand",
    "branch-label-mismatch": "the craft/branch label does not name this task; fix the label by hand",
    "detached-head": "check out the branch the design doc was committed on, then run execute again",
    "cut-failed": "the branch could not be cut from the base; fix the base by hand, then run execute again",
    "claim-write-failed": "lore could not write the claim; the cut was undone, so run execute again once lore works",
    "member-unknown": "name one of the listed member repositories",
}
CAUTION = "another session may hold this branch, so rebase only once no other session is working on it"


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
    ap.add_argument("--base")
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


def _git(repo, args: list[str]) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env,
                              timeout=GIT_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return subprocess.CompletedProcess(args, 124, "", "git unavailable")


def _camp(root) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["camp", "status", "--json"], cwd=str(root), capture_output=True, text=True,
                              timeout=CAMP_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return subprocess.CompletedProcess(["camp"], 124, "", "camp unavailable")


class Finding:
    def __init__(self, code: str, remedy: str | None = None):
        self.code, self.remedy = code, remedy or PREFLIGHT_REMEDIES[code]


class Repo:
    def __init__(self, name: str, path: Path):
        self.name, self.path = name, path
        self.findings: list[Finding] = []
        self.line = ""
        self.branch = ""


def _members(repo: str, env) -> tuple[Path | None, list[Repo], Path]:
    """(workspace root or None, the repos to check, the repository `repo` itself names or the root)."""
    found = run_dir.workspace_root(repo)
    if found is None:
        top = run_dir._repo_top(_run_dir_git, repo)
        found = run_dir.find_workspace(top)
        if found is None:
            return None, [Repo(top.name, top)], top
        root = found[0]
    else:
        top, root = found[0], found[0]
    repos = []
    for entry in found[1].get("members") or []:
        wp = entry.get("worktree_path") if isinstance(entry, dict) else None
        if isinstance(wp, str) and wp and Path(os.path.realpath(wp)).parent == Path(os.path.realpath(root)):
            name = entry.get("name") if isinstance(entry.get("name"), str) else os.path.basename(wp.rstrip("/"))
            repos.append(Repo(name, Path(os.path.realpath(wp))))
    return Path(os.path.realpath(root)), repos, top


def _run_dir_git(args, cwd):
    return _git(cwd, args)


def _remote_of(repo: Repo, base: str) -> str | None:
    head = base.split("/", 1)[0]
    if "/" not in base:
        return None
    remotes = _git(repo.path, ["remote"]).stdout.split()
    return head if head in remotes else None


def _camp_report(camp, root: Path) -> dict[str, dict]:
    done = camp(root)
    try:
        report = json.loads(done.stdout)
        members = report["members"]
        return {m["name"]: m for m in members if isinstance(m, dict) and isinstance(m.get("name"), str)}
    except (ValueError, KeyError, TypeError):
        raise StepFailed("camp-failed", "camp status --json gave no readable report") from None


def _drift(repos: list[Repo], root: Path | None, camp, base_arg: str | None) -> None:
    for r in repos:
        if not r.path.is_dir():
            r.findings.append(Finding("member-missing"))
            r.line = f"{r.name} member-missing"
            continue
        if not SAFE_MEMBER.fullmatch(r.name):
            r.findings.append(Finding("invalid-ref"))
            r.line = "<member> invalid-ref"
            continue
        head = _git(r.path, ["symbolic-ref", "--short", "HEAD"])
        branch = head.stdout.strip()
        if head.returncode != 0 or not branch:
            r.findings.append(Finding("detached-head"))
            r.line = f"{r.name} detached-head"
        elif not SAFE_REF.fullmatch(branch):
            r.findings.append(Finding("invalid-ref"))
            r.line = f"{r.name} invalid-ref"
        r.branch = branch
    live = [r for r in repos if not r.findings]
    bases = {r.name: base_arg or DEFAULT_BASE for r in live}
    fetched: dict[str, bool] = {}
    report: dict[str, dict] = {}

    def refresh(subject: list[Repo]) -> None:
        for r in subject:
            base = bases[r.name]
            remote = _remote_of(r, base) if SAFE_REF.fullmatch(base) else None
            fetched[r.name] = remote is None or _git(r.path, ["fetch", remote, "--quiet"]).returncode == 0

    if root is not None and live:
        refresh(live)
        report = _camp_report(camp, root)
        moved = [r for r in live if isinstance(report.get(r.name, {}).get("base"), str)
                 and report[r.name]["base"] != bases[r.name]]
        if moved:
            for r in moved:
                bases[r.name] = report[r.name]["base"]
            refresh([r for r in moved if SAFE_REF.fullmatch(bases[r.name])])
            report = _camp_report(camp, root)
    else:
        refresh(live)
    for r in live:
        base = bases[r.name]
        if not SAFE_REF.fullmatch(base):
            r.findings.append(Finding("invalid-ref"))
            r.line = f"{r.name} invalid-ref"
            continue
        if root is not None:
            facts = report.get(r.name) or {}
            behind, upstream = facts.get("behind"), facts.get("upstream")
        else:
            counted = _git(r.path, ["rev-list", "--count", f"HEAD..{base}"])
            behind = int(counted.stdout) if counted.returncode == 0 and counted.stdout.strip().isdigit() else None
            track = _git(r.path, ["for-each-ref", "--format=%(upstream:track)", f"refs/heads/{r.branch}"])
            upstream = "gone" if track.stdout.strip() == "[gone]" else "ok"
        if not isinstance(behind, int) or isinstance(behind, bool):
            r.findings.append(Finding("base-unresolvable"))
            r.line = f"{r.name} base-unresolvable"
            continue
        r.line = f"{r.name} behind={behind} upstream={'gone' if upstream == 'gone' else 'ok'}"
        if not fetched[r.name]:
            r.line += " fetch-failed"
        if behind > 0:
            how = (f"run `camp rebase{'' if base == DEFAULT_BASE else f' --onto {base}'}`" if root is not None
                   else f"run `git fetch {_remote_of(r, base) or '<remote>'} && git rebase {base}`")
            r.findings.append(Finding(
                "base-behind", f"{r.name} is behind {base} by {behind}: {how}; {CAUTION}"))
        if upstream == "gone":
            r.findings.append(Finding("upstream-gone", f"{r.name}: {PREFLIGHT_REMEDIES['upstream-gone']}"))


def _design_doc(label, root: Path | None, repos: list[Repo], top: Path) -> tuple[Repo | None, str, Finding | None, str]:
    """(the repo holding the doc, the path in it, a finding, the line to report)."""
    if not isinstance(label, str) or not SAFE_REF.fullmatch(label) or label.startswith("/") or ".." in label.split("/"):
        return None, "", Finding("design-doc-invalid"), "invalid-label"
    holder, path = None, label
    if root is not None:
        member, _, path = label.partition("/")
        holder = next((r for r in repos if r.name == member), None)
        if holder is None or not path:
            return None, "", Finding("design-doc-invalid", f"{PREFLIGHT_REMEDIES['design-doc-invalid']} "
                                     "(its first segment must be a workspace member)"), f"{label} no-such-member"
    else:
        holder = repos[0]
    if not (holder.path / path).resolve().is_relative_to(holder.path.resolve()):
        return None, "", Finding("design-doc-invalid"), f"{label} outside-repo"
    if not (holder.path / path).is_file():
        return holder, path, Finding("design-doc-missing"), f"{label} missing"
    if _git(holder.path, ["ls-files", "--error-unmatch", "--", path]).returncode != 0:
        return holder, path, Finding("design-doc-untracked"), f"{label} untracked"
    if _git(holder.path, ["diff", "--quiet", "HEAD", "--", path]).returncode != 0:
        return holder, path, Finding("design-doc-modified"), f"{label} modified"
    return holder, path, None, f"{label} committed"


def _notice(runner, read, name: str) -> str:
    specs = (read.sidecar.get("related") or {}).get("spec") if isinstance(read.sidecar.get("related"), dict) else None
    spec = specs[0] if isinstance(specs, list) and specs and isinstance(specs[0], str) else None
    could_not = ("The check for spec changes this slice has not adapted to could not be made; the build goes on. "
                 "Run /craft:adapt to check.")
    if spec is None:
        return could_not
    try:
        numbers = spec_adapt.read_adaptation(runner, spec, name, [], read.vault)["not-adapted"]
    except Refusal:
        return could_not
    if not numbers:
        return ""
    return (f"The spec has changes this slice has not adapted to (change-history entries "
            f"{', '.join(str(n) for n in numbers)}). Run /craft:adapt to adapt it; this build goes on as planned.")


def _preflight(runner, run: slice_steps.Run, name: str, repo: str, env, camp, base_arg: str | None):
    try:
        read = plan_write._read_parent(runner, name)
    except Refusal as r:
        raise StepFailed(r.reason_code, "the record could not be read") from None
    below = len(_graph(runner, read.vault, name)) > 1
    resumed = False
    try:
        resumed = json.loads((run.root / RESULT_FILES["entry"]).read_text()).get("outcome") == "resume"
    except (OSError, ValueError, AttributeError):
        pass
    if base_arg is not None and not SAFE_REF.fullmatch(base_arg):
        raise StepFailed("invalid-base", "--base fails the safe-value shape")
    root, repos, top = _members(repo, env)
    _drift(repos, root, camp, base_arg)

    findings = [f for r in repos for f in r.findings]
    fields: dict[str, list[str]] = {}
    target = None
    if len(repos) == 1:
        target = repos[0]
    if below:
        label = gather._labels(read.sidecar).get(DESIGN_LABEL)
        if label:
            holder, _, finding, line = _design_doc(label, root, repos, top)
            fields["design-doc"] = [line]
            if finding:
                findings.append(finding)
            if holder is not None:
                target = holder
    if root is not None and target is None and top != root:
        target = next((r for r in repos if r.path == top), None)
    if resumed:
        for r in [target] if target is not None else repos:
            if r.path.is_dir() and _git(r.path, ["status", "--porcelain", "--untracked-files=no"]).stdout.strip():
                findings.append(Finding("tree-dirty", f"{r.name}: {PREFLIGHT_REMEDIES['tree-dirty']}"))
    if below:
        note = _notice(runner, read, name)
        if note:
            fields["notice"] = [note]
    fields = {"repo": [r.line for r in repos], **fields}
    if target is not None:
        fields = {"target": [str(target.path)], **fields}
    if findings:
        codes = list(dict.fromkeys(f.code for f in findings))
        return "refused", {"reason-code": codes, "remedy": [f.remedy for f in findings], **fields}
    return "clear", fields


class Cut:
    """What a refused or failed claim write must undo: the checkout the cut left."""

    def __init__(self, repo: Repo, name: str, prev: str | None, prev_sha: str):
        self.repo, self.name, self.prev, self.prev_sha = repo, name, prev, prev_sha

    def undo(self) -> None:
        back = ["switch", "--", self.prev] if self.prev else ["switch", "--detach", self.prev_sha]
        _git(self.repo.path, back)
        _git(self.repo.path, ["branch", "-D", self.name])


def _claim_refused(code: str, remedy: str | None = None, **fields: str) -> tuple[str, dict]:
    return "refused", {"reason-code": [code], "remedy": [remedy or CLAIM_REMEDIES[code]],
                       **{k: [v] for k, v in fields.items()}}


def _git_said(done: subprocess.CompletedProcess) -> str:
    return gap_task.scrubbed((done.stderr or done.stdout or "git gave no message").strip(), 300)


def _answered_member(run: slice_steps.Run) -> str | None:
    """The words of the operator's answer to the latest target ask, read through the log and checked against the
    hash it recorded; None when no answer follows that ask."""
    found = run.state.events
    asks = [e["seq"] for e in found if slice_steps._kind(e) == "ask" and e["step"] == TARGET_STEP]
    answers = [e for e in found if slice_steps._kind(e) == "operator-answer" and e["step"] == TARGET_STEP
               and asks and e["seq"] >= max(asks)]
    if not answers:
        return None
    latest = max(answers, key=lambda e: (e["seq"], e.get("attempt", 0)))
    return plan_steps._stored_file(run, latest, "answerpath", "answersha", "answers").read_text(
        encoding="utf-8", errors="replace")


def _chosen_member(run: slice_steps.Run, repos: list[Repo]) -> tuple[Repo | None, bool]:
    """(the listed member the operator named, whether an answer was read)."""
    words = _answered_member(run)
    if words is None:
        return None, False
    name = words.strip()
    return next((r for r in repos if r.name == name), None), True


def _design_doc_path(label: str, root: Path | None) -> str:
    return label.partition("/")[2] if root is not None else label


def _cut(target: Repo, name: str, base: str, doc: str | None) -> tuple[Cut | None, tuple[str, dict] | None]:
    """Cut the task branch in `target`, carrying the design-doc commits listed for `doc`. (the cut to undo, or None
    when it was undone or never made; a refusal, when the cut was refused)."""
    path = target.path
    if not (SAFE_REF.fullmatch(name) and SAFE_REF.fullmatch(base)):
        return None, _claim_refused("invalid-ref")
    remote = _remote_of(target, base)
    if remote is not None and _git(path, ["fetch", remote, "--quiet"]).returncode != 0:
        return None, _claim_refused("fetch-failed")
    if _git(path, ["status", "--porcelain", "--untracked-files=no"]).stdout.strip():
        return None, _claim_refused("tree-dirty")
    taken = [f"refs/heads/{name}"] + ([f"refs/remotes/{remote}/{name}"] if remote else [])
    if any(_git(path, ["show-ref", "--verify", "--quiet", ref]).returncode == 0 for ref in taken):
        return None, _claim_refused("branch-taken")
    head = _git(path, ["symbolic-ref", "--short", "HEAD"])
    prev = head.stdout.strip() if head.returncode == 0 and head.stdout.strip() else None
    if doc is not None and prev is None:
        return None, _claim_refused("detached-head")
    picks: list[str] = []
    if doc is not None:
        picks = _git(path, ["log", "--reverse", "--format=%H", f"{base}..{prev}", "--", doc]).stdout.split()
        for sha in picks:
            touched = _git(path, ["show", "--name-only", "--format=", sha]).stdout.split()
            if touched != [doc]:
                return None, _claim_refused(
                    "design-doc-commit-mixed",
                    f"commit {sha[:12]} touches more than the design doc, so carrying it would carry unrelated work "
                    "onto the task branch; split it by hand, then run execute again")
    prev_sha = _git(path, ["rev-parse", "HEAD"]).stdout.strip()
    cut = Cut(target, name, prev, prev_sha)
    made = _git(path, ["switch", "-c", name, base])
    if made.returncode != 0:
        return None, _claim_refused("cut-failed", f"{CLAIM_REMEDIES['cut-failed']} ({_git_said(made)})")
    if picks:
        picked = _git(path, ["cherry-pick", "-S", *picks])
        if picked.returncode != 0:
            _git(path, ["cherry-pick", "--abort"])
            cut.undo()
            return None, _claim_refused(
                "cherry-pick-failed", f"carrying the design-doc commit onto the branch failed ({_git_said(picked)}); "
                "the cut was undone")
    return cut, None


def _load_executor_lessons(runner, run: slice_steps.Run) -> dict[str, list[str]]:
    argv = ["search", EXECUTOR_LESSON_QUERY, "--limit", EXECUTOR_LESSON_LIMIT]
    try:
        done = runner(argv)
    except (OSError, subprocess.TimeoutExpired):
        return {"executor-lessons": ["error"]}
    lines = done.stdout.splitlines()
    count = next((int(m.group(1)) for m in (SEARCH_COUNT.match(ln) for ln in lines[:3]) if m), None)
    if done.returncode != 0 or count is None:
        return {"executor-lessons": ["error"]}
    fields = {"executor-lessons": ["loaded" if count else "empty"], "executor-lessons-count": [str(count)]}
    if count:
        path = run.root / "claim-executor-lessons.txt"
        path.write_text(done.stdout)
        fields["executor-lessons-file"] = [str(path)]
    return fields


def _load_test_value_lessons(runner, run: slice_steps.Run, target: Path) -> dict[str, list[str]]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        test_value.main(["lessons", "load", "--repo", str(target), "--agent-instruction-file",
                                str(target / "CLAUDE.md")], lore=runner)
    printed = out.getvalue().splitlines()
    loaded = printed[-1].removeprefix("lessons-loaded: ") if printed and printed[-1].startswith("lessons-loaded: ") else ""
    if not loaded.isdigit():
        return {"test-value-lessons": ["failed"]}
    fields = {"test-value-lessons": [loaded]}
    reason = next((ln.removeprefix("reason-code: ") for ln in err.getvalue().splitlines()
                   if ln.startswith("reason-code: ")), None)
    if reason:
        fields["test-value-reason"] = [reason]
    if int(loaded):
        path = run.root / "claim-test-value-lessons.txt"
        path.write_text(out.getvalue())
        fields["test-value-lessons-file"] = [str(path)]
    return fields


def _claim(runner, run: slice_steps.Run, name: str, repo: str, env, camp, base_arg: str | None):
    entry = slice_steps.read_json(run.root / RESULT_FILES["entry"], "entry-missing")
    pre = slice_steps.read_json(run.root / RESULT_FILES["preflight"], "preflight-missing")
    if not isinstance(entry, dict) or entry.get("outcome") not in ("ready", "resume", "standalone"):
        raise StepFailed("entry-not-passed", "the entry step did not pass")
    if not isinstance(pre, dict) or pre.get("outcome") != "clear":
        raise StepFailed("preflight-not-clear", "the preflight did not come back clear")
    if base_arg is not None and not SAFE_REF.fullmatch(base_arg):
        raise StepFailed("invalid-base", "--base fails the safe-value shape")
    try:
        read = plan_write._read_parent(runner, name)
    except Refusal as r:
        raise StepFailed(r.reason_code, "the record could not be read") from None
    labels = gather._labels(read.sidecar)
    resumed = entry["outcome"] == "resume"
    root, repos, _ = _members(repo, env)
    named = (pre.get("fields") or {}).get("target") or []
    if named:
        target = next((r for r in repos if str(r.path) == named[0]), Repo(Path(named[0]).name, Path(named[0])))
    else:
        target, answered = _chosen_member(run, repos)
        if target is None:
            fields = {"members": [r.name for r in repos]}
            if answered:
                return "needs-target", {**fields, "reason-code": ["member-unknown"],
                                        "remedy": [CLAIM_REMEDIES["member-unknown"]]}
            return "needs-target", fields
    base_fields = {"target": [str(target.path)]}

    def refuse(code: str, remedy: str | None = None, **more: str):
        outcome, fields = _claim_refused(code, remedy, **more)
        return outcome, {**base_fields, **fields}

    if resumed:
        branch = labels.get(BRANCH_LABEL)
        if read.sidecar.get("status") != "in-progress" or branch != name or not gather._shape_ok(name):
            return refuse("branch-label-mismatch")
        if _git(target.path, ["show-ref", "--verify", "--quiet", f"refs/heads/{name}"]).returncode != 0:
            return refuse("branch-missing", branch=name)
        if _git(target.path, ["status", "--porcelain", "--untracked-files=no"]).stdout.strip():
            return refuse("tree-dirty", branch=name)
        head = _git(target.path, ["symbolic-ref", "--short", "HEAD"]).stdout.strip()
        if head != name and _git(target.path, ["switch", "--", name]).returncode != 0:
            return refuse("tree-dirty", branch=name)
        outcome, fields = "resumed", {**base_fields, "branch": [name]}
    else:
        base = base_arg or DEFAULT_BASE
        if root is not None:
            reported = _camp_report(camp, root).get(target.name, {}).get("base")
            base = reported if isinstance(reported, str) else base
        doc = None
        label = labels.get(DESIGN_LABEL)
        if entry["outcome"] == "ready" and label:
            doc = _design_doc_path(label, root)
        cut, refusal = _cut(target, name, base, doc)
        if refusal is not None:
            outcome, fields = refusal
            return outcome, {**base_fields, "branch": [name], "base": [base], **fields}
        written = runner(["record", "update", f"task/{name}", "--vault", read.vault, "--status", "in-progress",
                          "--label", f"{BRANCH_LABEL}={name}"])
        if written.returncode != 0:
            cut.undo()
            return refuse("claim-write-failed", branch=name, base=base)
        outcome, fields = "claimed", {**base_fields, "branch": [name], "base": [base]}
    fields.update(_load_executor_lessons(runner, run))
    fields.update(_load_test_value_lessons(runner, run, target.path))
    return outcome, fields


def _store(run: slice_steps.Run, step: str, outcome: str, fields: dict) -> None:
    sp.write_json_atomically(str(run.root / RESULT_FILES[step]), {"step": step, "outcome": outcome, "fields": fields})


def main(argv: list[str], *, runner=None, env=None, git=None, now=None, hostname=None, camp=None) -> int:
    runner = runner or found_work.lore_runner
    camp = camp or _camp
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
        elif a.step == "preflight":
            outcome, fields = _preflight(runner, run, name, a.repo, env, camp, a.base)
        elif a.step == "claim":
            outcome, fields = _claim(runner, run, name, a.repo, env, camp, a.base)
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
