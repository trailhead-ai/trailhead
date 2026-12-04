#!/usr/bin/env python3
"""Per-run directory: where a run's files live, who may write them, and the
step and attempt positions that come from the event log, never from the disk.

    run_dir.py open   --spec S [--ritual R] [--session ID]
    run_dir.py begin  [--run R] --step NAME [--branches a,b] [--task T]
                      [--outcomes A,B] [--success A] [--require A=claim+claim ...]
    run_dir.py retry  [--run R] --branch B
    run_dir.py put    [--run R] --branch B --attempt K --kind full [--text REPORT]
    run_dir.py check  [--run R] --branch B --context returned|resume
    run_dir.py status [--run R] [--json]
    run_dir.py close  [--run R] [--outcome completed|failed|abandoned]
    run_dir.py path   [--run R]

Every command takes --repo (default: the current directory) and --vault (the
vault root holding events/; default: the personal vault).

Placement. Inside a camp workspace (the parent of the checkout's git top level
holds a manifest.json whose members[].worktree_path real-paths to that top
level) the directory is <workspace>/craft-runs/<runid>/, outside every member
worktree, so it goes with the workspace. Anywhere else it is
<cache>/craft/runs/<runid>/ where <cache> is $XDG_CACHE_HOME (absolute) else
~/.cache. Directories are 0700 and files 0600; a symlink on any path is
refused, and every path is built from pattern-checked components that must
resolve inside the run root.

Contents. run.json (runid, spec, host, workspace, placement, created_at), .lock
(informational holder line: host, pid, process start, time) and, under
steps/<seq>-<step>/, step.json (seq, step, task, branches, outcomes, success
outcomes, and the evidence claims each success outcome requires, all supplied
at begin) and one folder per branch holding attempt-<k>/ with report.json,
full.md and evidence/.

Position lives in the log. The current seq is the run's last step-entered
event; a branch's current attempt is its last attempt-started with no
attempt-verdict for it. The directory is a cache of files named by numbers the
log assigned. begin and retry write the event first and create the folder
second, under an exclusive flock on .lock held for the whole command, put
included. A crash between the two leaves an open attempt with no folder; check
--context resume records it interrupted and retry then proceeds. put writes
only into an attempt the log shows as open (stale-attempt otherwise), so a
worker left over from an earlier attempt cannot overwrite the current one.

Fail closed. Position is derived only from a clean read: a line the reader
skipped that is not provably another run's makes the command refuse with
log-gap, naming file and line.

Who may write. begin, retry, put, check and close refuse with not-run-holder
off the host holding the run. A workspace-placed run is held by the owner its
manifest names, compared against the camp-declared host name only; a manifest
with no owner is an ownerless workspace, held by the host it is on. A
cache-placed run is held by the host named in its run-opened event. The refusal
names the holder.

Transfer. camp transfer carries member worktrees, their history and
conversations, never the workspace directory's craft-runs/, and it sets the
receiving manifest's owner to the receiving host. The run continues on the
receiving host from the log with a fresh run directory; earlier full reports
stay on the sending host.

Default run. --run may be left out only when exactly one run is open for this
workspace, or outside a workspace for this repository (run-opened records the
first 16 hex digits of the SHA-256 of the repository root's real path).
status without --run lists every open run with the time since its last event.

check --branch B --context returned|resume records the attempt's verdict: a
report present is valid; a missing report is failed (returned) or interrupted
(resume).

close writes run-closed, removes a cache-placed directory whose run.json names
the run, and leaves a workspace-placed one to go with its workspace.

Every refusal prints "reason-code: <code>" and a line saying what to do next on
stderr and exits 2. Codes: usage, unsafe-value, bad-kind, not-a-repo, unsafe-dir,
symlink, no-run-dir, outside-runs-root, not-run-holder, wrong-placement,
unknown-run, no-open-run, ambiguous-run, run-closed, attempt-open,
attempt-not-open, attempt-valid, unknown-branch, stale-attempt, log-gap,
credential-shaped, folder-failed, bad-manifest, plus any event writer code.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import criterion_gate
import events

PROG = "run_dir.py"
GIT_TIMEOUT_SECONDS = 30.0
LOCK_NAME = ".lock"
WORKSPACE_RUNS_DIR = "craft-runs"
STEPS_DIR = "steps"

_GIT_ENV_STRIP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")
RUNID_RE = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")
STEP_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
CLAIM_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
OUTCOME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
HOST_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

CLOSE_OUTCOMES = ("completed", "failed", "abandoned")
CONTEXTS = ("returned", "resume")
PUT_KINDS = {"full": "full.md"}
REPORT_FILE = "report.json"

NEXT_STEP = {
    "usage": "run with --help to see the arguments",
    "unsafe-value": "use a name matching the pattern the reason shows",
    "not-a-repo": "pass --repo naming a git checkout",
    "unsafe-dir": "remove or fix the directory the reason names, then retry",
    "symlink": "remove the symlink the reason names, then retry",
    "no-run-dir": "the run directory is a local cache; run begin or open on this host to recreate it",
    "outside-runs-root": "leave that directory alone and close the run from its own checkout",
    "wrong-placement": "run the command from a checkout in the run's own workspace",
    "unknown-run": "pass --run <runid> naming a run the event log shows",
    "no-open-run": "run open to start a run, or pass --run <runid>",
    "run-closed": "open a new run",
    "attempt-open": "run check for the open attempts of this step, then begin or retry",
    "attempt-not-open": "begin or retry to start an attempt",
    "attempt-valid": "nothing to retry; begin the next step",
    "unknown-branch": "pass a branch the current step began with",
    "stale-attempt": "put into the attempt status shows as open",
    "log-gap": "repair or remove the line the reason names in the vault's events folder, then retry",
    "credential-shaped": "rename the field the reason names so the scrub leaves it unchanged",
    "folder-failed": "clear what blocks the folder, then run check --context resume and retry",
    "bad-manifest": "repair the workspace manifest",
}


class Refusal(Exception):
    def __init__(self, message: str, code: str, next_step: str | None = None):
        self.code = code
        self.next_step = next_step or NEXT_STEP.get(code, "see the reason above")
        super().__init__(message)


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_STRIP}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, env=env, timeout=GIT_TIMEOUT_SECONDS
        )
    except (subprocess.TimeoutExpired, OSError):
        return subprocess.CompletedProcess(args, 124, "", "git unavailable")


def _check(value, pattern: re.Pattern, what: str):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Refusal(f"{what} {str(value)[:60]!r} is not a safe name ({pattern.pattern})", "unsafe-value")
    return value


def _scrub_clean(value: str, what: str) -> None:
    if criterion_gate.scrub_credential_shaped(value) != value:
        raise Refusal(f"the {what} would be rewritten by the credential scrub", "credential-shaped")


# -- placement --------------------------------------------------------------


def _repo_top(git, repo: str) -> Path:
    p = Path(repo)
    if not p.is_dir():
        raise Refusal(f"--repo {repo[:60]!r} is not a directory", "not-a-repo")
    r = git(["rev-parse", "--show-toplevel"], p)
    if r.returncode != 0 or not r.stdout.strip():
        raise Refusal(f"{repo[:60]!r} is not a git repository", "not-a-repo")
    return Path(os.path.realpath(r.stdout.strip()))


def find_workspace(top: Path) -> tuple[Path, dict] | None:
    ws = top.parent
    try:
        data = json.loads((ws / "manifest.json").read_text())
    except (OSError, ValueError):
        return None
    members = data.get("members") if isinstance(data, dict) else None
    if not isinstance(members, list):
        return None
    for m in members:
        wp = m.get("worktree_path") if isinstance(m, dict) else None
        if isinstance(wp, str) and wp and os.path.realpath(wp) == str(top):
            return ws, data
    return None


def _cache_root(env) -> Path:
    xdg = env.get("XDG_CACHE_HOME", "")
    if xdg and os.path.isabs(xdg):
        return Path(xdg)
    return Path(env.get("HOME") or os.path.expanduser("~")) / ".cache"


class Placement:
    def __init__(self, kind, base, parts, workspace, manifest, repokey):
        self.kind = kind
        self.base = base
        self.parts = parts
        self.runs_root = base.joinpath(*parts)
        self.workspace = workspace
        self.manifest = manifest
        self.repokey = repokey


def _place(git, repo: str, env) -> Placement:
    top = _repo_top(git, repo)
    repokey = hashlib.sha256(str(top).encode()).hexdigest()[:16]
    found = find_workspace(top)
    if found is not None:
        ws, manifest = found
        group, slug = manifest.get("group"), manifest.get("slug")
        key = f"{group}/{slug}"
        if not (isinstance(group, str) and isinstance(slug, str) and events.WORKSPACE_RE.fullmatch(key)):
            raise Refusal("the workspace manifest names no group and slug", "bad-manifest")
        return Placement("workspace", ws, [WORKSPACE_RUNS_DIR], key, manifest, repokey)
    return Placement("cache", _cache_root(env), ["craft", "runs"], "none", None, repokey)


def _mkdirs_0700(path: Path) -> None:
    missing = []
    cur = path
    while not cur.exists() and cur != cur.parent:
        missing.append(cur)
        cur = cur.parent
    for d in reversed(missing):
        os.mkdir(d, 0o700)
        os.chmod(d, 0o700)


def _own_dir(path: Path) -> None:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise Refusal(f"{path} is a symlink", "symlink")
    if not stat.S_ISDIR(st.st_mode):
        raise Refusal(f"{path} is not a directory", "unsafe-dir")
    if st.st_uid != os.getuid():
        raise Refusal(f"{path} is not owned by the current user", "unsafe-dir")
    if st.st_mode & 0o022:
        raise Refusal(f"{path} is writable by group or others", "unsafe-dir")


def _ensure_chain(base: Path, parts: list[str]) -> Path:
    _mkdirs_0700(base)
    cur = base
    for part in parts:
        cur = cur / part
        try:
            os.mkdir(cur, 0o700)
            os.chmod(cur, 0o700)
        except FileExistsError:
            pass
        _own_dir(cur)
    return cur


def _run_root(pl: Placement, runid: str) -> Path:
    return pl.runs_root / _check(runid, RUNID_RE, "runid")


def _mkdir_inside(root: Path, parts: list[str]) -> Path:
    """Create root/parts as directories, refusing a symlink or non-directory on the way."""
    cur = root
    for part in parts:
        if part in ("", ".", "..") or "/" in part:
            raise Refusal(f"path component {part[:40]!r} is not safe", "unsafe-value")
        cur = cur / part
        try:
            os.mkdir(cur, 0o700)
        except FileExistsError:
            pass
        except OSError as e:
            raise Refusal(f"cannot create {cur}: {e.strerror}", "folder-failed") from None
        st = os.lstat(cur)
        if stat.S_ISLNK(st.st_mode):
            raise Refusal(f"{cur} is a symlink", "symlink")
        if not stat.S_ISDIR(st.st_mode):
            raise Refusal(f"{cur} is not a directory", "folder-failed")
    real_root = os.path.realpath(root)
    if os.path.commonpath([real_root, os.path.realpath(cur)]) != real_root:
        raise Refusal(f"{cur} resolves outside the run root", "outside-runs-root")
    return cur


def _atomic_write(directory: Path, name: str, data: bytes) -> Path:
    target = directory / name
    if os.path.lexists(target) and (target.is_symlink() or not target.is_file()):
        raise Refusal(f"{target.name} is a symlink or not a regular file", "symlink")
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".put-", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return target


# -- lock -------------------------------------------------------------------


def _pid_start(pid: int) -> int | None:
    try:
        rest = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return int(rest[19])
    except (OSError, IndexError, ValueError):
        return None


@contextlib.contextmanager
def _locked(run_root: Path, host: str, now):
    try:
        fd = os.open(run_root / LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        raise Refusal(f"cannot take the run lock: {e.strerror}", "symlink" if e.errno == 40 else "unsafe-dir") from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        info = {"host": host, "pid": os.getpid(), "pid_start": _pid_start(os.getpid()),
                "time": now().astimezone(timezone.utc).isoformat(timespec="seconds")}
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps(info).encode())
        yield
    finally:
        os.close(fd)


# -- the event log ----------------------------------------------------------


def _month_of(runid: str) -> str:
    return f"{runid[:4]}-{runid[4:6]}"


def _skip_is_another_runs(vault: Path, rel: str, line: int, runid: str | None) -> bool:
    try:
        text = (vault / rel).read_text(encoding="utf-8", errors="replace").split("\n")
        obj = json.loads(text[line - 1])
    except (OSError, ValueError, IndexError):
        return False
    owner = obj.get("runid") if isinstance(obj, dict) else None
    if not isinstance(owner, str):
        return False
    return runid is None or owner != runid


def _read(vault: Path, runid: str | None):
    try:
        found, skips = events.read_events(
            vault, run=runid, since_month=_month_of(runid) if runid else None
        )
    except OSError:
        raise events.EventRefused("read-failed") from None
    for rel, line, code in skips:
        if not _skip_is_another_runs(vault, rel, line, runid):
            raise Refusal(f"the event log has a line this run cannot account for: {rel}:{line} ({code})", "log-gap")
    return found


class Branch:
    def __init__(self):
        self.started = {}
        self.verdicts = {}

    @property
    def last(self) -> int:
        return max(self.started)

    @property
    def open(self) -> bool:
        return self.last not in self.verdicts

    def count(self, verdict: str) -> int:
        return sum(1 for v in self.verdicts.values() if v["data"]["verdict"] == verdict)


class RunState:
    def __init__(self, evs: list[dict]):
        self.events = evs
        self.opened = next((e for e in evs if e["type"].endswith(".run-opened.v1")), None)
        self.closed = any(e["type"].endswith(".run-closed.v1") for e in evs)
        entered = [e for e in evs if e["type"].endswith(".step-entered.v1")]
        self.entered = max(entered, key=lambda e: e["seq"]) if entered else None
        self.seq = self.entered["seq"] if self.entered else 0
        self.step = self.entered["step"] if self.entered else None
        self.task = self.entered.get("task") if self.entered else None
        self.branches: dict[str, Branch] = {}
        for e in evs:
            if e["seq"] != self.seq or not self.entered:
                continue
            if e["type"].endswith(".attempt-started.v1"):
                self.branches.setdefault(e["branch"], Branch()).started[e["attempt"]] = e
            elif e["type"].endswith(".attempt-verdict.v1"):
                self.branches.setdefault(e["branch"], Branch()).verdicts[e["attempt"]] = e
        self.branches = {k: b for k, b in self.branches.items() if b.started}

    def last_time(self, branch: str | None = None) -> str:
        pool = [e for e in self.events if branch is None or (e["seq"] == self.seq and e["branch"] == branch)]
        return max(e["time"] for e in pool)


def _utc(value: str) -> datetime:
    return datetime.fromisoformat(value[:-1] + "+00:00")


def _since(ctx, value: str) -> int:
    return max(0, int((ctx.now() - _utc(value)).total_seconds()))


# -- context ----------------------------------------------------------------


class Ctx:
    def __init__(self, a, git, env, now, runner, hostname, token):
        self.git = git
        self.env = env
        self.now = now
        self.runner = runner
        self.hostname = hostname
        self.token = token
        self.vault_arg = getattr(a, "vault", None)
        self._vault = None
        self._host = None

    @property
    def vault(self) -> Path:
        if self._vault is None:
            self._vault = Path(self.vault_arg) if self.vault_arg else events.resolve_vault(self.runner)
        return self._vault

    @property
    def host(self) -> str:
        if self._host is None:
            self._host = events.host_name(self.env, self.hostname)
        return self._host

    def emit(self, kind, data, opened, *, step, seq, branch, attempt, task=None):
        return events.append_event(
            kind, data, runid=opened["runid"], workspace=opened["workspace"],
            session=opened["session"], ritual=opened["ritual"], step=step, seq=seq,
            branch=branch, attempt=attempt, spec=opened["spec"], task=task,
            host=self.host, now=self.now, vault_root=self.vault, env=self.env,
        )


def _open_runs(ctx: Ctx, pl: Placement) -> list[tuple[dict, str]]:
    found = _read(ctx.vault, None)
    by_run: dict[str, list[dict]] = {}
    for e in found:
        by_run.setdefault(e["runid"], []).append(e)
    out = []
    for runid, evs in sorted(by_run.items()):
        state = RunState(evs)
        o = state.opened
        if o is None or state.closed or o["workspace"] != pl.workspace:
            continue
        if pl.kind == "cache" and o["data"]["repokey"] != pl.repokey:
            continue
        out.append((o, state.last_time()))
    return out


def _choose(ctx: Ctx, pl: Placement, run_arg: str | None) -> RunState:
    if run_arg is not None:
        runid = _check(run_arg, RUNID_RE, "--run")
        state = RunState(_read(ctx.vault, runid))
        if state.opened is None:
            raise Refusal(f"the event log shows no run {runid}", "unknown-run")
        if state.opened["workspace"] != pl.workspace:
            raise Refusal(
                f"run {runid} belongs to workspace {state.opened['workspace']}, not {pl.workspace}", "wrong-placement"
            )
        return state
    candidates = _open_runs(ctx, pl)
    if not candidates:
        raise Refusal("no run is open here", "no-open-run")
    if len(candidates) > 1:
        names = " ".join(o["runid"] for o, _ in candidates)
        raise Refusal(f"{len(candidates)} runs are open here: {names}", "ambiguous-run", "pass --run <runid>")
    return RunState(_read(ctx.vault, candidates[0][0]["runid"]))


def _holder(ctx: Ctx, pl: Placement, opened: dict | None) -> str | None:
    """The host holding the run, or None when the workspace is ownerless."""
    if pl.kind == "workspace":
        if "owner" not in pl.manifest:
            return None
        owner = pl.manifest["owner"]
        return owner if isinstance(owner, str) and owner else "an unreadable owner"
    return opened["source"][len("craft/"):]


def _assert_holder(ctx: Ctx, pl: Placement, opened: dict | None) -> None:
    holder = _holder(ctx, pl, opened)
    if holder is None:
        return
    here = events.declared_host_name(ctx.env) if pl.kind == "workspace" else ctx.host
    if here != holder:
        raise Refusal(
            f"this run is held by {holder}",
            "not-run-holder",
            f"transfer the workspace to this host with camp transfer, or resume the run on {holder}",
        )


def _ensure_root(ctx: Ctx, pl: Placement, opened: dict) -> Path:
    runid = opened["runid"]
    root = _ensure_chain(pl.base, [*pl.parts, runid])
    meta = root / "run.json"
    if not os.path.lexists(meta):
        info = {
            "runid": runid, "spec": opened["spec"], "host": ctx.host, "workspace": pl.workspace,
            "placement": pl.kind, "created_at": ctx.now().astimezone(timezone.utc).isoformat(timespec="seconds"),
        }
        _atomic_write(root, "run.json", (json.dumps(info, indent=2) + "\n").encode())
    return root


def _with_run(ctx: Ctx, a, fn):
    """Choose the run, check the holder, then run fn under the run lock."""
    pl = _place(ctx.git, a.repo, ctx.env)
    state = _choose(ctx, pl, a.run)
    _assert_holder(ctx, pl, state.opened)
    root = _ensure_root(ctx, pl, state.opened)
    with _locked(root, ctx.host, ctx.now):
        state = RunState(_read(ctx.vault, state.opened["runid"]))
        return fn(pl, root, state)


def _attempt_parts(state: RunState, branch: str, attempt: int) -> list[str]:
    return [STEPS_DIR, f"{state.seq:04d}-{state.step}", branch, f"attempt-{attempt}"]


def _rel(parts: list[str], name: str) -> str:
    return "/".join([*parts, name])


# -- commands ---------------------------------------------------------------


def _cmd_open(ctx: Ctx, a) -> int:
    pl = _place(ctx.git, a.repo, ctx.env)
    _check(a.spec, NAME_RE, "--spec")
    _check(a.ritual, NAME_RE, "--ritual")
    _check(a.session, NAME_RE, "--session")
    if pl.kind == "workspace":
        _assert_holder(ctx, pl, None)
    moment = ctx.now().astimezone(timezone.utc)
    runid = f"{moment.strftime('%Y%m%dT%H%M%SZ')}-{ctx.token()}"
    opened = {"runid": runid, "workspace": pl.workspace, "session": a.session, "ritual": a.ritual, "spec": a.spec}
    event = ctx.emit("run-opened", {"repokey": pl.repokey}, opened, step="open", seq=0, branch="run", attempt=0)
    root = _ensure_root(ctx, pl, {**opened, "source": event["source"]})
    print(f"run: {runid}")
    print(f"run-dir: {root}")
    print(f"placement: {pl.kind}")
    return 0


def _parse_names(raw: str, pattern: re.Pattern, what: str) -> list[str]:
    names = [n for n in raw.split(",") if n] if raw else []
    for n in names:
        _check(n, pattern, what)
    if len(set(names)) != len(names):
        raise Refusal(f"{what} repeats a name", "unsafe-value")
    return names


def _step_info(a, step: str, seq: int, branches: list[str]) -> dict:
    outcomes = _parse_names(a.outcomes, OUTCOME_RE, "--outcomes")
    success = _parse_names(a.success, OUTCOME_RE, "--success")
    requires = {}
    for item in a.require:
        outcome, _, claims = item.partition("=")
        _check(outcome, OUTCOME_RE, "--require outcome")
        requires[outcome] = _parse_names(claims.replace("+", ","), CLAIM_RE, "--require claim")
    for name in success:
        if name not in outcomes:
            raise Refusal(f"success outcome {name} is not among --outcomes", "usage")
    for name in requires:
        if name not in success:
            raise Refusal(f"--require names {name}, which is not a success outcome", "usage")
    return {"seq": seq, "step": step, "task": a.task, "branches": branches, "outcomes": outcomes,
            "success_outcomes": success, "evidence_required": requires}


def _cmd_begin(ctx: Ctx, a) -> int:
    step = _check(a.step, STEP_RE, "--step")
    branches = _parse_names(a.branches, STEP_RE, "--branches") or ["worker"]
    if a.task is not None:
        _check(a.task, NAME_RE, "--task")

    def run(pl, root, state):
        if state.closed:
            raise Refusal("the run is closed", "run-closed")
        open_branches = [n for n, b in state.branches.items() if b.open]
        if open_branches:
            raise Refusal(f"branches with an open attempt: {' '.join(sorted(open_branches))}", "attempt-open")
        seq = state.seq + 1
        info = _step_info(a, step, seq, branches)
        step_parts = [STEPS_DIR, f"{seq:04d}-{step}"]
        _scrub_clean(step, "step")
        for b in branches:
            _scrub_clean(b, "branch")
            _scrub_clean(_rel([*step_parts, b, "attempt-1"], REPORT_FILE), "path")
        opened = state.opened
        ctx.emit("step-entered", {}, opened, step=step, seq=seq, branch="all", attempt=0, task=a.task)
        for b in branches:
            ctx.emit("attempt-started", {}, opened, step=step, seq=seq, branch=b, attempt=1, task=a.task)
        step_dir = _mkdir_inside(root, step_parts)
        _atomic_write(step_dir, "step.json", (json.dumps(info, indent=2) + "\n").encode())
        print(f"seq: {seq}")
        print(f"step: {step}")
        for b in branches:
            d = _mkdir_inside(root, [*step_parts, b, "attempt-1"])
            print(f"branch: {b} attempt: 1 dir: {d}")
        return 0

    return _with_run(ctx, a, run)


def _cmd_retry(ctx: Ctx, a) -> int:
    branch = _check(a.branch, STEP_RE, "--branch")

    def run(pl, root, state):
        if state.closed:
            raise Refusal("the run is closed", "run-closed")
        b = state.branches.get(branch)
        if b is None:
            raise Refusal(f"the current step has no branch {branch}", "unknown-branch")
        if b.open:
            raise Refusal(f"branch {branch} attempt {b.last} is still open", "attempt-open")
        if b.verdicts[b.last]["data"]["verdict"] == "valid":
            raise Refusal(f"branch {branch} attempt {b.last} is valid", "attempt-valid")
        attempt = b.last + 1
        parts = _attempt_parts(state, branch, attempt)
        ctx.emit("attempt-started", {}, state.opened, step=state.step, seq=state.seq, branch=branch,
                 attempt=attempt, task=state.task)
        d = _mkdir_inside(root, parts)
        print(f"branch: {branch} attempt: {attempt} dir: {d}")
        return 0

    return _with_run(ctx, a, run)


def _cmd_put(ctx: Ctx, a) -> int:
    if a.kind not in PUT_KINDS:
        raise Refusal(f"--kind {a.kind[:40]!r} is not one of {' '.join(PUT_KINDS)}", "bad-kind")
    branch = _check(a.branch, STEP_RE, "--branch")
    if a.text is not None and not a.text:
        raise Refusal("--text is empty", "usage")
    if a.text is None:
        data = ctx.stdin.read()
        if not data:
            raise Refusal("nothing on stdin to write", "usage")
    else:
        data = a.text.encode("utf-8", "surrogateescape")
        if not data.endswith(b"\n"):
            data += b"\n"

    def run(pl, root, state):
        if state.closed:
            raise Refusal("the run is closed", "run-closed")
        b = state.branches.get(branch)
        if b is None or not b.open or b.last != a.attempt:
            raise Refusal(f"branch {branch} attempt {a.attempt} is not the open attempt", "stale-attempt")
        d = _mkdir_inside(root, _attempt_parts(state, branch, a.attempt))
        target = _atomic_write(d, PUT_KINDS[a.kind], data)
        print(f"{PROG}: wrote {target}")
        return 0

    return _with_run(ctx, a, run)


def _judge_report(attempt_dir: Path, context: str) -> tuple[str, str, bytes | None]:
    """Verdict, reason-code and report bytes for an attempt's report."""
    path = attempt_dir / REPORT_FILE
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        fd = None
    if fd is not None:
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                chunks = []
                while chunk := os.read(fd, 1 << 20):
                    chunks.append(chunk)
                return "valid", "report-present", b"".join(chunks)
        finally:
            os.close(fd)
    if context == "resume":
        return "interrupted", "report-missing", None
    return "failed", "report-missing", None


def _cmd_check(ctx: Ctx, a) -> int:
    branch = _check(a.branch, STEP_RE, "--branch")
    if a.context not in CONTEXTS:
        raise Refusal(f"--context {a.context[:40]!r} is not one of {' '.join(CONTEXTS)}", "usage")

    def run(pl, root, state):
        if state.closed:
            raise Refusal("the run is closed", "run-closed")
        b = state.branches.get(branch)
        if b is None:
            raise Refusal(f"the current step has no branch {branch}", "unknown-branch")
        if not b.open:
            raise Refusal(f"branch {branch} attempt {b.last} already has a verdict", "attempt-not-open")
        parts = _attempt_parts(state, branch, b.last)
        attempt_dir = root.joinpath(*parts)
        if any(os.path.islink(root.joinpath(*parts[: i + 1])) for i in range(len(parts))):
            raise Refusal(f"{attempt_dir} is or sits under a symlink", "symlink")
        verdict, reason, report = _judge_report(attempt_dir, a.context)
        data = {"verdict": verdict, "reason": reason}
        if report is not None:
            data["reportpath"] = _rel(parts, REPORT_FILE)
            data["reportsha"] = events.short_hash(report)
        ctx.emit("attempt-verdict", data, state.opened, step=state.step, seq=state.seq, branch=branch,
                 attempt=b.last, task=state.task)
        print(f"branch: {branch} attempt: {b.last}")
        print(f"verdict: {verdict}")
        print(f"reason: {reason}")
        return 0

    return _with_run(ctx, a, run)


def _branch_report(ctx: Ctx, state: RunState) -> dict:
    out = {}
    for name in sorted(state.branches):
        b = state.branches[name]
        last = b.verdicts.get(b.last)
        out[name] = {
            "state": "open" if b.open else last["data"]["verdict"],
            "attempt": b.last,
            "last_verdict": last["data"]["verdict"] if last else None,
            "reason": last["data"]["reason"] if last else None,
            "failed": b.count("failed"),
            "interrupted": b.count("interrupted"),
            "since_seconds": _since(ctx, state.last_time(name)),
        }
    return out


def _cmd_status(ctx: Ctx, a) -> int:
    pl = _place(ctx.git, a.repo, ctx.env)
    if a.run is None:
        listing = [
            {"run": o["runid"], "spec": o["spec"], "since_seconds": _since(ctx, last)}
            for o, last in _open_runs(ctx, pl)
        ]
        if a.json:
            print(json.dumps({"open_runs": listing}))
        elif not listing:
            print("open runs: none")
        else:
            print("open runs:")
            for r in listing:
                print(f"run: {r['run']} spec: {r['spec']} since-last-event: {r['since_seconds']}s")
        return 0
    state = _choose(ctx, pl, a.run)
    runid = state.opened["runid"]
    root = _run_root(pl, runid)
    present = root.is_dir() and not root.is_symlink()
    branches = _branch_report(ctx, state)
    if a.json:
        print(json.dumps({
            "run": runid, "spec": state.opened["spec"], "placement": pl.kind,
            "state": "closed" if state.closed else "open", "seq": state.seq, "step": state.step,
            "run_dir_present": present, "branches": branches,
        }))
        return 0
    print(f"run: {runid} spec: {state.opened['spec']} placement: {pl.kind} state: {'closed' if state.closed else 'open'}")
    print(f"seq: {state.seq} step: {state.step or 'none'}")
    for name, r in branches.items():
        print(
            f"branch: {name} state: {r['state']} attempt: {r['attempt']} last-verdict: {r['last_verdict'] or 'none'} "
            f"reason: {r['reason'] or 'none'} failed: {r['failed']} interrupted: {r['interrupted']} "
            f"since-last-event: {r['since_seconds']}s"
        )
    if not present:
        print("note: the run directory is a local cache and is not on this machine")
    return 0


def _cmd_path(ctx: Ctx, a) -> int:
    pl = _place(ctx.git, a.repo, ctx.env)
    runid = _choose(ctx, pl, a.run).opened["runid"]
    print(f"run-dir: {_run_root(pl, runid)}")
    print(f"placement: {pl.kind}")
    return 0


def _cache_dir_names_run(pl: Placement, root: Path, runid: str) -> bool:
    """True when root is a directory to remove, False when it is absent; refuses anything else."""
    if not os.path.lexists(root):
        return False
    real_root = Path(os.path.realpath(pl.runs_root))
    if root.is_symlink() or Path(os.path.realpath(root)).parent != real_root:
        raise Refusal(f"{root} does not resolve to a run directory under {real_root}", "outside-runs-root")
    try:
        named = json.loads((root / "run.json").read_text()).get("runid")
    except (OSError, ValueError, AttributeError):
        named = None
    if named != runid:
        raise Refusal(f"{root} holds run.json naming {str(named)[:40]!r}, not {runid}", "outside-runs-root")
    return True


def _cmd_close(ctx: Ctx, a) -> int:
    if a.outcome not in CLOSE_OUTCOMES:
        raise Refusal(f"--outcome {a.outcome[:40]!r} is not one of {' '.join(CLOSE_OUTCOMES)}", "usage")
    pl = _place(ctx.git, a.repo, ctx.env)
    state = _choose(ctx, pl, a.run)
    _assert_holder(ctx, pl, state.opened)
    runid = state.opened["runid"]
    root = _run_root(pl, runid)
    present = pl.kind == "cache" and _cache_dir_names_run(pl, root, runid)
    lock = _locked(root, ctx.host, ctx.now) if os.path.isdir(root) and not root.is_symlink() else contextlib.nullcontext()
    with lock:
        state = RunState(_read(ctx.vault, runid))
        if state.closed:
            raise Refusal("the run is already closed", "run-closed")
        ctx.emit("run-closed", {"outcome": a.outcome}, state.opened, step=state.step or "close",
                 seq=state.seq, branch="run", attempt=0)
        removed = False
        if present:
            shutil.rmtree(root)
            removed = True
    print(f"run: {runid} closed ({a.outcome})")
    print(f"run-dir: {'removed' if removed else 'left in place'} {root}")
    return 0


# -- entry ------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("open", "begin", "retry", "put", "check", "status", "close", "path"):
        s = sub.add_parser(name, exit_on_error=False)
        s.add_argument("--repo", default=".")
        s.add_argument("--vault")
        if name != "open":
            s.add_argument("--run")
        if name == "open":
            s.add_argument("--spec", required=True)
            s.add_argument("--ritual", default="craft")
            s.add_argument("--session", default="none")
        if name == "begin":
            s.add_argument("--step", required=True)
            s.add_argument("--branches", default="")
            s.add_argument("--task")
            s.add_argument("--outcomes", default="")
            s.add_argument("--success", default="")
            s.add_argument("--require", action="append", default=[])
        if name in ("retry", "put", "check"):
            s.add_argument("--branch", required=True)
        if name == "put":
            s.add_argument("--attempt", required=True, type=int)
            s.add_argument("--kind", required=True)
            s.add_argument("--text")
        if name == "check":
            s.add_argument("--context", required=True)
        if name == "status":
            s.add_argument("--json", action="store_true")
        if name == "close":
            s.add_argument("--outcome", default="completed")
    return p


COMMANDS = {
    "open": _cmd_open, "begin": _cmd_begin, "retry": _cmd_retry, "put": _cmd_put,
    "check": _cmd_check, "status": _cmd_status, "close": _cmd_close, "path": _cmd_path,
}


def main(argv=None, *, git=_git, stdin=None, now=None, env=None, runner=None, hostname=None, token=None) -> int:
    try:
        try:
            a = _parser().parse_args(sys.argv[1:] if argv is None else argv)
        except (argparse.ArgumentError, SystemExit):
            raise Refusal("bad arguments", "usage")
        ctx = Ctx(
            a, git, os.environ if env is None else env,
            now or (lambda: datetime.now(timezone.utc)), runner, hostname,
            token or (lambda: secrets.token_hex(3)),
        )
        ctx.stdin = stdin or sys.stdin.buffer
        return COMMANDS[a.cmd](ctx, a)
    except Refusal as r:
        print(f"{PROG}: reason: {r}", file=sys.stderr)
        print(f"{PROG}: reason-code: {r.code}", file=sys.stderr)
        print(f"{PROG}: next: {r.next_step}", file=sys.stderr)
        return 2
    except events.EventRefused as r:
        print(f"{PROG}: reason: {r.reason}", file=sys.stderr)
        print(f"{PROG}: reason-code: {r.code}", file=sys.stderr)
        print(f"{PROG}: next: fix what the reason names; nothing was written to the log", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
