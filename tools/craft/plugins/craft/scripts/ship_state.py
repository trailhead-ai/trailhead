#!/usr/bin/env python3
"""Ship state: whether the pull request of a built slice's branch is open, merged, closed or absent.

    read_ship_states(root, parents, gh, clock, budget=DEFAULT_BUDGET_SECONDS, *,
                     per_call_timeout=PER_CALL_TIMEOUT_SECONDS)

`root` is a workspace root (a directory holding a `manifest.json` that is an object with a `members` list, whose
elements list `worktree_path` and `name`) or a lone checkout; any other `manifest.json` at the root is that checkout's
own file. A manifest counts only at a root that is no git checkout and only when every member's `worktree_path` is
absolute and directly inside the root (as run_dir.workspace_root requires); a checkout's committed manifest never
sends git to a directory it names, and git runs with core.fsmonitor off and no hooks. `parents` is a list of `(parent,
branch)` pairs: the done slice parent's id and its `craft/branch` label. `gh(argv, timeout) ->
subprocess.CompletedProcess` runs gh (`run_gh` is the real one); `clock() -> float` is a monotonic clock in seconds;
`budget` caps the total gh time of the whole call, below `run_engine.SCRIPT_TIMEOUT_SECONDS`. Git is run for real, in
the members, with the repository-selecting GIT_* variables dropped from its environment; gh is pinned to github.com
whatever GH_HOST says.

It returns a `ShipRead`: `states` maps each parent classified so far to `open`, `merged`, `closed` or `unshipped`,
`pulls` maps a parent classified `open` or `closed` to the `PullRef(repo, number)` of the pull request that decided it
(the newest (highest-numbered) open or closed-unmerged one in the list of the member that decided; for closed, the
first such member in manifest order; merged and unshipped parents have no entry), and `refusal` is the first `Refusal`
(None when every parent classified), with `parent` the one it arose for. The read stops at the first refusal, so no gh
call follows it.

The forge is asked of every member whose origin parses as a github.com owner/repo, in manifest order, for pull
requests with the head `OWNER:BRANCH` in any state, whether or not that member holds the branch: members are read
until the first open pull request (the parent is open and a later member is never asked). Otherwise closed when any
pull request is closed unmerged, else unshipped when a holding member (its worktree has the branch checked out)
has no pull request, else merged. Within one repository's list open outranks merged outranks closed. Merged is a
closed pull request whose `merged_at` is a non-null string; closed unmerged has `merged_at` null; any other shape
of `merged_at`, a state other than open and closed, or a malformed element refuses `pr-unreadable`, and a failed,
timed-out or unparsable gh answer is never read as "no pull request".

The branch-state checks run only after the forge reads, so member order never decides. They decide between
unshipped, merged and a refusal: a holder with no pull request must have no tracked change (`dirty-tree`); with no
pull request and no holder the first member with the branch as `refs/heads` is named and refuses
`stale-worktree`, `branch-in-sibling-worktree`, `detached-head` or `branch-not-checked-out`; with the branch in no
member `branch-not-found`. A workspace with no github.com origin refuses `no-forge-member` before any gh call.

A `Refusal` is built only from fixed codes, the member name (manifest, charset-checked), the validated branch label,
the parsed repo and the PR number, and for `branch-in-sibling-worktree` the worktree path when it is a plain
absolute path; nothing git or gh printed reaches it. `fields()` gives them under the names the gate prints:
`reason-code`, `detail-code`, `member`, `branch`, `worktree`, `repo`, `number` (a field that is None is left out).
`lines()` gives the `key: value` lines a refused step stores: `reason-code`, then `detail` (the fixed detail
line), then the other fields that are set.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


REFUSAL_CODES = frozenset(
    {
        "pr-unreadable",
        "invalid-branch-label",
        "branch-not-found",
        "no-forge-member",
        "forge-budget-spent",
        "branch-not-checked-out",
        "branch-in-sibling-worktree",
        "stale-worktree",
        "detached-head",
        "dirty-tree",
    }
)
PER_CALL_TIMEOUT_SECONDS = 30
DEFAULT_BUDGET_SECONDS = 240
GIT_TIMEOUT_SECONDS = 30
LABEL_MAX = 200

_GIT_STRIP_RE = re.compile(
    r"GIT_(DIR|WORK_TREE|INDEX_FILE|OBJECT_DIRECTORY|COMMON_DIR|NAMESPACE|CEILING_DIRECTORIES"
    r"|ALTERNATE_OBJECT_DIRECTORIES|PREFIX|CONFIG_COUNT|CONFIG_PARAMETERS|CONFIG_KEY_\d+|CONFIG_VALUE_\d+)"
)
LABEL_RE = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._/-]*")
MEMBER_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
WORKTREE_PATH_RE = re.compile(r"/[A-Za-z0-9._/-]*")
_OWNER = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}"
_REPO = r"[A-Za-z0-9._-]{1,100}"
ORIGIN_RES = tuple(
    re.compile(rf"{prefix}({_OWNER})/({_REPO})/?")
    for prefix in (r"https://github\.com/", r"git@github\.com:", r"ssh://git@github\.com/")
)

DETAIL_TEXT = {
    "gh-failed": "gh failed reading the pull requests",
    "gh-timeout": "gh timed out reading the pull requests",
    "gh-unavailable": "gh could not be run",
    "not-json": "gh answered with something that is not JSON",
    "not-a-list": "gh answered with something that is not a list of pull requests",
    "bad-pull-element": "a pull request in the answer is malformed",
    "bad-merged-at": "a closed pull request has an unreadable merged_at",
    "bad-state": "a pull request has a state that is neither open nor closed",
    "label-invalid": "the craft/branch label is not a safe branch name",
    "no-such-branch": "no member has the branch and no pull request was found for it",
    "no-github-origin": "no workspace member has a github.com origin to ask for pull requests",
    "budget-spent": "the forge time budget was spent before this pull request was read",
    "not-checked-out": "the branch is not checked out in any member",
    "sibling-worktree": "the branch is checked out in a worktree outside this workspace",
    "stale-worktree": "the worktree that has the branch checked out is stale",
    "detached-head": "the member's head is detached and no member has the branch checked out",
    "tracked-changes": "the member has the branch checked out with tracked changes",
    "status-failed": "the member's tracked changes could not be read",
}


@dataclass(frozen=True)
class Refusal:
    code: str
    detail: str
    member: str | None = None
    branch: str | None = None
    worktree: str | None = None
    repo: str | None = None
    number: int | None = None

    def fields(self) -> dict:
        out = {"reason-code": self.code, "detail-code": self.detail}
        for key in ("member", "branch", "worktree", "repo", "number"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        return out

    def lines(self) -> list[str]:
        fields = self.fields()
        return [f"reason-code: {fields.pop('reason-code')}", f"detail: {self.detail_line()}",
                *(f"{key}: {value}" for key, value in fields.items())]

    def detail_line(self) -> str:
        subject = []
        if self.member:
            subject.append(f"member {self.member}")
        if self.repo:
            subject.append(f"repo {self.repo}")
        if self.number is not None:
            subject.append(f"pull request #{self.number}")
        if self.branch:
            subject.append(f"branch {self.branch}")
        text = DETAIL_TEXT[self.detail]
        return f"{', '.join(subject)}: {text}" if subject else text


@dataclass(frozen=True)
class PullRef:
    repo: str
    number: int


@dataclass
class ShipRead:
    states: dict = field(default_factory=dict)
    pulls: dict = field(default_factory=dict)
    refusal: Refusal | None = None
    parent: str | None = None


@dataclass(frozen=True)
class Member:
    name: str
    path: str
    real: str
    repo: str | None


class _Stop(Exception):
    def __init__(self, refusal: Refusal):
        self.refusal = refusal


def run_gh(argv, timeout):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def _git(args, cwd):
    try:
        return subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd,
            capture_output=True, text=True, errors="replace", timeout=GIT_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL,
            env={**{k: v for k, v in os.environ.items() if not _GIT_STRIP_RE.fullmatch(k)}, "GIT_OPTIONAL_LOCKS": "0"},
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return subprocess.CompletedProcess(args, 127, "", "")


def parse_origin(url: str) -> str | None:
    for pattern in ORIGIN_RES:
        m = pattern.fullmatch(url)
        if m:
            owner, repo = m.groups()
            repo = repo.removesuffix(".git")
            if repo in ("", ".", ".."):
                return None
            return f"{owner}/{repo}"
    return None


def valid_label(label) -> bool:
    return (
        isinstance(label, str)
        and 0 < len(label) <= LABEL_MAX
        and LABEL_RE.fullmatch(label) is not None
        and ".." not in label
        and "//" not in label
    )


def _is_workspace_root(root: Path, listed: list) -> bool:
    """A manifest is a workspace's own only at a root that is no git checkout, and when every member it lists is an
    absolute path directly inside that root, as run_dir.workspace_root requires; a checkout's committed manifest.json
    never sends git to a directory it names."""
    if os.path.lexists(root / ".git"):
        return False
    real_root = os.path.realpath(root)
    for m in listed:
        path = m.get("worktree_path") if isinstance(m, dict) else None
        if not isinstance(path, str) or not os.path.isabs(path):
            return False
        stripped = path.rstrip("/")
        if os.path.basename(stripped) in ("", ".", "..") or os.path.realpath(os.path.dirname(stripped)) != real_root:
            return False
    return True


def _load_members(root) -> list[Member]:
    root = Path(root)
    entries: list[tuple[object, object]] = []
    listed = None
    try:
        data = json.loads((root / "manifest.json").read_text())
    except (OSError, ValueError, RecursionError):
        data = None
    if isinstance(data, dict) and isinstance(data.get("members"), list) and _is_workspace_root(root, data["members"]):
        listed = data["members"]
    if listed is None:
        entries.append((root.name, str(root)))
    else:
        for m in listed:
            if isinstance(m, dict):
                entries.append((m.get("name"), m.get("worktree_path")))
    members = []
    for name, path in entries:
        if not isinstance(path, str) or not path:
            continue
        name = name if isinstance(name, str) else os.path.basename(path.rstrip("/"))
        if not MEMBER_NAME_RE.fullmatch(name):
            continue
        origin = _git(["config", "--get", "remote.origin.url"], path)
        repo = parse_origin(origin.stdout.rstrip("\n")) if origin.returncode == 0 else None
        members.append(Member(name, path, os.path.realpath(path), repo))
    return members


class _Budget:
    def __init__(self, clock, budget, per_call):
        self.clock = clock
        self.budget = budget
        self.per_call = per_call
        self.start = clock()

    def timeout(self):
        left = self.budget - (self.clock() - self.start)
        return None if left <= 0 else min(self.per_call, left)


def _stop(code, detail, **kw):
    return _Stop(Refusal(code, detail, **kw))


def _pull_rank(pull, member, repo, branch):
    """The (classification, number) of one pulls-list element, or a refusal."""

    def bad(detail, number=None):
        return _stop("pr-unreadable", detail, member=member.name, repo=repo, branch=branch, number=number)

    if not isinstance(pull, dict) or "state" not in pull or not isinstance(pull.get("head"), dict):
        raise bad("bad-pull-element")
    number = pull.get("number")
    if not isinstance(number, int) or isinstance(number, bool):
        raise bad("bad-pull-element")
    state = pull["state"]
    if state == "open":
        return "open", number
    if state != "closed":
        raise bad("bad-state", number)
    if "merged_at" not in pull:
        raise bad("bad-merged-at", number)
    merged_at = pull["merged_at"]
    if merged_at is None:
        return "closed", number
    if isinstance(merged_at, str):
        return "merged", number
    raise bad("bad-merged-at", number)


PRECEDENCE = ("open", "merged", "closed")


def _read_member(member, branch, gh, budget):
    """(kind, number) for the pull requests of one member's origin: kind is open, merged, closed or none; number is
    the highest (newest) of the open (or closed-unmerged) ones when kind is open (or closed), else None."""
    stop = lambda code, detail: _stop(code, detail, member=member.name, repo=member.repo, branch=branch)  # noqa: E731
    timeout = budget.timeout()
    if timeout is None:
        raise stop("forge-budget-spent", "budget-spent")
    owner = member.repo.split("/")[0]
    argv = [
        "gh", "api", "--hostname", "github.com", "--method", "GET", f"repos/{member.repo}/pulls",
        "-f", f"head={owner}:{branch}", "-f", "state=all", "-f", "per_page=100",
    ]  # fmt: skip
    try:
        result = gh(argv, timeout)
    except subprocess.TimeoutExpired:
        if timeout < budget.per_call:
            raise stop("forge-budget-spent", "budget-spent") from None
        raise stop("pr-unreadable", "gh-timeout") from None
    except OSError:
        raise stop("pr-unreadable", "gh-unavailable") from None
    if result.returncode != 0:
        raise stop("pr-unreadable", "gh-failed")
    try:
        pulls = json.loads(result.stdout)
    except (TypeError, ValueError, RecursionError):
        raise stop("pr-unreadable", "not-json") from None
    if not isinstance(pulls, list):
        raise stop("pr-unreadable", "not-a-list")
    ranked = [_pull_rank(p, member, member.repo, branch) for p in pulls]
    kind = next((k for k in PRECEDENCE if any(r == k for r, _ in ranked)), "none")
    numbers = [n for r, n in ranked if r == kind]
    return kind, (max(numbers) if kind in ("open", "closed") else None)


def _holds(member, branch) -> bool:
    r = _git(["symbolic-ref", "-q", "HEAD"], member.path)
    return r.returncode == 0 and r.stdout.strip() == f"refs/heads/{branch}"


def _worktrees(member) -> list[dict]:
    """The records of `git worktree list --porcelain -z`: NUL ends an attribute, an empty field ends a record."""
    r = _git(["worktree", "list", "--porcelain", "-z"], member.path)
    out = r.stdout if r.returncode == 0 else ""
    records, current = [], None
    for attr in out.split("\0"):
        if attr == "":
            current = None
        elif attr.startswith("worktree "):
            current = {"path": attr[len("worktree "):], "branch": None, "prunable": False}
            records.append(current)
        elif current is not None:
            if attr.startswith("branch "):
                current["branch"] = attr[len("branch "):]
            elif attr == "prunable" or attr.startswith("prunable "):
                current["prunable"] = True
    return records


def _diagnose(queried, members, branch):
    """The refusal for a branch with no pull request and no holding member."""
    found = next(
        (
            m
            for m in queried
            if _git(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], m.path).returncode == 0
        ),
        None,
    )
    if found is None:
        return _stop("branch-not-found", "no-such-branch", branch=branch)
    named = {"member": found.name, "branch": branch}
    record = next((r for r in _worktrees(found) if r["branch"] == f"refs/heads/{branch}"), None)
    if record is not None:
        if record["prunable"] or not os.path.exists(record["path"]):
            return _stop("stale-worktree", "stale-worktree", **named)
        real = os.path.realpath(record["path"])
        if real not in {m.real for m in members}:
            worktree = real if WORKTREE_PATH_RE.fullmatch(real) else None
            return _stop("branch-in-sibling-worktree", "sibling-worktree", worktree=worktree, **named)
    if _git(["symbolic-ref", "-q", "HEAD"], found.path).returncode == 1:
        return _stop("detached-head", "detached-head", **named)
    return _stop("branch-not-checked-out", "not-checked-out", **named)


def _classify(branch, members, gh, budget):
    queried = [m for m in members if m.repo]
    if not valid_label(branch):
        raise _stop("invalid-branch-label", "label-invalid")
    if not queried:
        raise _stop("no-forge-member", "no-github-origin", branch=branch)
    kinds = []
    closed = None
    for member in queried:
        kind, number = _read_member(member, branch, gh, budget)
        if kind == "open":
            return "open", PullRef(member.repo, number)
        if kind == "closed" and closed is None:
            closed = PullRef(member.repo, number)
        kinds.append(kind)
    if closed is not None:
        return "closed", closed
    holders = [m for m, kind in zip(queried, kinds) if kind == "none" and _holds(m, branch)]
    if holders:
        for holder in holders:
            status = _git(["status", "--porcelain", "--untracked-files=no"], holder.path)
            named = {"member": holder.name, "branch": branch}
            if status.returncode != 0:
                raise _stop("dirty-tree", "status-failed", **named)
            if status.stdout.strip():
                raise _stop("dirty-tree", "tracked-changes", **named)
        return "unshipped", None
    if "merged" in kinds:
        return "merged", None
    raise _diagnose(queried, members, branch)


def read_ship_states(
    root, parents, gh, clock, budget=DEFAULT_BUDGET_SECONDS, *, per_call_timeout=PER_CALL_TIMEOUT_SECONDS
):
    members = _load_members(root)
    spend = _Budget(clock, budget, per_call_timeout)
    states: dict = {}
    pulls: dict = {}
    for parent, branch in parents:
        try:
            states[parent], pull = _classify(branch, members, gh, spend)
        except _Stop as stop:
            return ShipRead(states, pulls, stop.refusal, parent)
        if pull is not None:
            pulls[parent] = pull
    return ShipRead(states, pulls)
