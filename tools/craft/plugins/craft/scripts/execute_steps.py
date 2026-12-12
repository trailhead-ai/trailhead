#!/usr/bin/env python3
"""Execute steps: the one script every script step of the execute step file names.

    execute_steps.py --repo R --run RUNID --step entry|preflight --spec PARENT [--vault V] [--base REF]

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

REASON_CODES names every reason-code a refusal can carry; the step file routes the outcome, and a stop says the
reason. A script that could not run, or a run opened for another parent, is a failed step: stderr gets
`execute_steps.py: reason-code: <code>` and the exit is 2.

The script's own stdout is kept in the run directory as JSON (`entry-result.json` or `preflight-result.json`: `{step, outcome, fields}`).
"""

from __future__ import annotations

import argparse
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
import plan_write  # noqa: E402
import run_dir  # noqa: E402
import slice_steps  # noqa: E402
import spec_adapt  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

PROG = "execute_steps.py"
OUTCOMES = {"entry": ("refused", "ready", "resume", "standalone"), "preflight": ("refused", "clear")}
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
}
RESULT_FILES = {"entry": "entry-result.json", "preflight": "preflight-result.json"}
DESIGN_LABEL = "craft/design-doc"
DEFAULT_BASE = "origin/main"
SAFE_REF = re.compile(r"^[A-Za-z0-9._/-]+$")
SAFE_MEMBER = re.compile(r"^[A-Za-z0-9._-]+$")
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
