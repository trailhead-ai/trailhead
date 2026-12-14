#!/usr/bin/env python3
"""Per-run directory: where a run's files live, who may write them, and the
step and attempt positions that come from the event log, never from the disk.

    run_dir.py open   --spec S [--ritual R] [--session ID]
    run_dir.py begin  [--run R] --step NAME [--branches a,b] [--task T]
                      [--outcomes A,B] [--success A] [--require A=claim+claim ...] [--require-file A=name+name ...]
                      [--require-key FILE=key+key ...] [--check-file FILE=module ...] [--clean-allow PATH ...]
    run_dir.py retry  [--run R] --branch B [--outcomes A,B --success A --require A=claim+claim ...
                      --require-file A=name+name ... --clean-allow PATH ...] [--again]
    run_dir.py put    [--run R] --branch B --seq N --attempt K --kind full|report [--text BODY]
    run_dir.py check  [--run R] --branch B --attempt N --context returned|resume [--dry-run]
    run_dir.py acknowledge [--run R] --file F --line N
    run_dir.py status [--run R] [--json]
    run_dir.py close  [--run R] [--outcome completed|failed|abandoned]
    run_dir.py path   [--run R]

Every command takes --repo (default: the current directory) and --vault (the
vault root holding events/; default: the personal vault). `main` also takes `annotate`, a callable from an
event kind to extra data fields that every event the command writes then carries (the run engine uses it to
stamp the operator session's usage), and `read_run` is the read the run engine drives a run from.

Placement. Inside a camp workspace (the parent of the checkout's git top level
holds a manifest.json whose members[].worktree_path real-paths to that top
level), or from the workspace root itself (--repo holds a manifest.json listing
a member worktree directly inside it, which is where a camp-workspace session
starts; it is not a git checkout), the directory is
<workspace>/craft-runs/<runid>/, outside every member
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
--context resume --attempt N records it interrupted and retry then proceeds. put writes
only into an attempt the log shows as open (stale-attempt otherwise), so a
worker left over from an earlier attempt cannot overwrite the current one.

Fail closed. Position is derived only from a clean read: a line the reader
skipped that is not provably another run's makes the command refuse with
log-gap, naming file and line. The log is never edited, so a damaged line is
cleared by `acknowledge --file F --line N`, which appends a line-acknowledged
event naming that skipped line (refused with not-a-gap when the line is not
one this run cannot account for); a later read of the run no longer refuses for
it, and any other damaged line still does. Listing the open runs (choosing a default run, status without --run)
only warns about a skipped line on stderr and goes on; the command that then acts on a run re-reads its log
and fails closed.

Who may write. begin, retry, put, check, acknowledge and close refuse with not-run-holder
off the host holding the run. A workspace-placed run is held by the owner its
manifest names, compared against the camp-declared host name only; a manifest
with no owner is an ownerless workspace, held by the host it is on. A
cache-placed run is held by the host named in its run-opened event. The refusal
names the holder. The rule stops two hosts, or a worker left on a former host,
from writing one run by accident; it is not a defence against a hostile process
of the same user, which controls the environment and hosts.toml the host name is
read from.

Transfer. camp transfer carries member worktrees, their history and
conversations, never the workspace directory's craft-runs/, and it sets the
receiving manifest's owner to the receiving host. The run continues on the
receiving host from the log with a fresh run directory; earlier full reports
stay on the sending host.

Default run. --run may be left out only when exactly one run is open for this
workspace, or outside a workspace for this repository (run-opened records the
first 16 hex digits of the SHA-256 of the repository root's real path).
status without --run lists every open run with the time since its last event.

Report. report.json is {outcome, summary, decision, files, evidence}: outcome is
one of step.json's outcomes; summary is non-empty (any length is accepted; a
display of it clips it to three lines of 200 characters); decision is null or {question, options (two or more),
recommendation (one of the options)}; files are paths inside the attempt
folder, each a regular file reached through no symlink (a symlink is refused
with symlink, a folder, FIFO or device with file-not-regular), and check
re-validates them so a file swapped after put fails the attempt; evidence names
claims out of committed, pushed and clean.
put --kind report refuses a report that breaks the shape. The summary and
decision are free text and stay in the run directory; an event carries only
the report's path and hash.

check --branch B --attempt N --context returned|resume records the attempt's verdict: a
missing report is failed (returned) or interrupted (resume); a report that
breaks the shape is failed with the shape's reason-code. --attempt is required and names the attempt the
caller means: under the run lock, in the callback that refuses attempt-not-open, check refuses stale-attempt when N
is not the branch's newest attempt (below it or not started yet), before any verdict is written; the newest
attempt that already holds a verdict is attempt-not-open, and a check without --attempt is refused usage, so a
late check from a session whose attempt was settled and retried cannot judge the retry. --dry-run judges the
same way and prints the verdict and reason it would record, writing no event. A success outcome must
list every claim step.json requires for it, and each listed claim needs the
file evidence.py wrote at <attempt>/evidence/<claim>.json with ok true; for
committed and clean its head must equal the checkout's HEAD at check time.
A missing or foreign file or an unlisted required claim is failed with
evidence-missing; a file showing ok false or an older head is failed with
evidence-contradicts-report. A clean file also carries the allow list it was
taken with; step.json's clean_allow (begin's --clean-allow, empty when absent)
is the widest list it may carry: an entry is covered when it equals an allowed
entry or sits under an allowed directory prefix ending in "/". A wider list is
failed with clean-allow-too-wide, and a clean file with no allow list is
evidence-missing. Otherwise the report is valid. check and retry refuse a
symlink anywhere under the run root, the evidence folder included. retry refuses a branch whose newest attempt is
open (attempt-open) or valid (attempt-valid); with --again it opens a new attempt after a valid one too, which the
run engine uses for the stop advisor's branch, answered once per round of the operator's words.

A success outcome may also name files (begin's --require-file, kept in step.json as files_required): each must
be a regular file in the attempt folder, listed or not, and a name ending in .json must hold one JSON object. A
`--require-key FILE=key+key` (kept as file_keys) also needs each key to hold a non-empty string in that object.
A `--check-file FILE=module` (kept as file_checks) hands the file to `check_file(path)` of that module in the
scripts directory (`check_file(path, run_dir=<the run root>)` when it takes a `run_dir`, so a check reads the run's own
files and never searches upward): None passes, and (reason-code, reason) fails the report with that reason-code.
Such a module may also hold `REMEDIES`, reason-code to what to change, which `remedy_for` hands a retrying worker. The
failed attempt-verdict records the check's own refusal message as `detail` (scrubbed, printable, at most 400
characters), so the retry is told what the check refused, not only the code; a failure no file check judged records no
detail.
A missing file is failed with file-missing, an unreadable one or one without its keys with file-malformed.

close writes run-closed, removes a cache-placed directory whose run.json names
the run, and leaves a workspace-placed one to go with its workspace.

Every refusal prints "reason-code: <code>" and a line saying what to do next on
stderr and exits 2. Codes: usage, unsafe-value, bad-kind, not-a-repo, unsafe-dir,
symlink, no-run-dir, outside-runs-root, not-run-holder, wrong-placement,
unknown-run, no-open-run, ambiguous-run, run-closed, attempt-open,
attempt-not-open, attempt-valid, unknown-branch, stale-attempt, log-gap,
credential-shaped, folder-failed, report-unreadable, too-large, bad-manifest, step-file-missing, step-mismatch,
report-not-json, report-shape, outcome-unknown, summary-empty,
decision-shape, decision-options-few,
recommendation-not-an-option, files-shape, file-outside-attempt, file-missing, file-malformed,
evidence-shape, evidence-claim-unknown, evidence-missing,
evidence-contradicts-report, not-a-gap, file-not-regular, clean-allow-too-wide,
plus any event writer code.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import hashlib
import importlib
import inspect
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import criterion_gate
import events
import evidence

PROG = "run_dir.py"
GIT_TIMEOUT_SECONDS = 30.0
LOCK_NAME = ".lock"
WORKSPACE_RUNS_DIR = "craft-runs"
STEPS_DIR = "steps"
SLICE_RITUAL = "slice"
SLICE_RESULT_FILE_STEPS = {"recheck": "prepare", "rebuild": "prepare"}


def result_file(step: str, ritual: str) -> str:
    """The run-directory file a script step stores its result in: `<step>-result.json`, except that in the slice
    ritual recheck and rebuild share the prepare step's file, which is where the end action and the stop messages
    read it; another ritual's steps of those names keep their own files."""
    shared = SLICE_RESULT_FILE_STEPS if ritual == SLICE_RITUAL else {}
    return f"{shared.get(step, step)}-result.json"

_GIT_ENV_STRIP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")
STEP_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
CLAIM_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
REQUIRED_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,59}$")
CHECK_MODULE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
CHECK_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
OUTCOME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")

CLOSE_OUTCOMES = ("completed", "failed", "abandoned")
CONTEXTS = ("returned", "resume")
PUT_KINDS = {"full": "full.md", "report": "report.json"}
REPORT_FILE = "report.json"
STEP_FILE = "step.json"
EVIDENCE_DIR = "evidence"
REPORT_KEYS = frozenset({"outcome", "summary", "decision", "files", "evidence"})
EVIDENCE_MAX_BYTES = 1 << 16
REPORT_MAX_BYTES = 1 << 20
FULL_MAX_BYTES = 16 << 20

NEXT_STEP = {
    "usage": "run with --help to see the arguments",
    "unsafe-value": "use a name matching the pattern the reason shows",
    "not-a-repo": "pass --repo naming a git checkout or a camp workspace root",
    "unsafe-dir": "remove or fix the directory the reason names, then retry",
    "symlink": "remove the symlink the reason names, then retry",
    "not-a-gap": "pass --file and --line exactly as the log-gap refusal named them",
    "no-run-dir": "the run directory is a local cache; run begin or open on this host to recreate it",
    "outside-runs-root": "leave that directory alone and close the run from its own checkout",
    "wrong-placement": "run the command from a checkout in the run's own workspace",
    "unknown-run": "pass --run <runid> naming a run the event log shows",
    "no-open-run": "run open to start a run, or pass --run <runid>",
    "run-closed": "open a new run",
    "report-changed": "put the report again for the new attempt and leave it alone once it is put and checked",
    "attempt-open": (
        "run check --context resume --attempt N for each open attempt (N is the attempt status shows open), "
        "then begin or retry"
    ),
    "attempt-not-open": "begin or retry to start an attempt",
    "attempt-valid": "nothing to retry; begin the next step",
    "unknown-branch": "pass a branch the current step began with",
    "stale-attempt": "put, or run check --attempt N, for the attempt status shows as open (N is that attempt)",
    "log-gap": "stop and report the file and line the reason names to the operator; do not edit the log",
    "credential-shaped": "rename the field the reason names so the scrub leaves it unchanged",
    "folder-failed": (
        "clear what blocks the folder, then run check --context resume --attempt N (N is the attempt status "
        "shows open) and retry"
    ),
    "bad-manifest": "repair the workspace manifest",
    "step-mismatch": "pass --outcomes, --success and --require exactly as begin had them",
    "step-file-missing": (
        "run check --context resume --attempt N (N is the attempt status shows open), then retry the branch "
        "again passing --outcomes, --success and --require as begin had them"
    ),
    "report-missing": "write the report at report_file before you finish",
    "report-not-json": "write the report as one JSON object and put it again",
    "report-shape": "write exactly the keys outcome, summary, decision, files and evidence, and put it again",
    "outcome-unknown": "set outcome to one of the outcomes step.json lists and put it again",
    "summary-empty": "write a summary of one to three lines and put it again",
    "decision-shape": "make decision null or {question, options, recommendation} and put it again",
    "decision-options-few": "give a decision at least two options, or set decision to null, and put it again",
    "recommendation-not-an-option": "make the recommendation one of the options and put it again",
    "files-shape": "make files a list of paths inside the attempt folder and put it again",
    "file-outside-attempt": "list only files inside the attempt folder and put it again",
    "file-not-regular": "list only regular files, not folders, pipes or devices, and put it again",
    "file-missing": "write the listed file into the attempt folder, or drop it from files, and put it again",
    "file-malformed": "write the required file as one JSON object into the attempt folder and put it again",
    "evidence-shape": "make evidence a list of claim names and put it again",
    "report-unreadable": (
        "write a report the parser can read: no NUL bytes, modest nesting and at most 1 MiB; "
        "retry the branch if the attempt already failed"
    ),
    "too-large": "shorten what is put: a report is at most 1 MiB and a full report at most 16 MiB",
    "evidence-claim-unknown": "name only committed, pushed or clean in evidence and put it again",
    "evidence-missing": (
        "run evidence.py for every claim the outcome requires into the attempt's evidence folder, "
        "list each in the report, then retry"
    ),
    "evidence-contradicts-report": (
        "make the claim true (commit, push or clean up), rerun evidence.py for it, and retry"
    ),
    "clean-allow-too-wide": (
        "rerun evidence.py clean with an --allow list inside the step's clean allow list, or begin the step "
        "with a wider --clean-allow, and retry"
    ),
}
RETRY_NEXT = "retry the branch to open a new attempt, then put a corrected report into it"
_RETRY_WITH_EVIDENCE = (
    "retry the branch to open a new attempt, run evidence.py for every claim into the new attempt's "
    "evidence folder, then put the report"
)
VERDICT_NEXT = {
    "report-missing": "retry the branch to open a new attempt, then put the report into it",
    "step-file-missing": "retry the branch passing --outcomes, --success and --require as begin had them",
    "evidence-missing": _RETRY_WITH_EVIDENCE,
    "evidence-contradicts-report": _RETRY_WITH_EVIDENCE,
    "clean-allow-too-wide": _RETRY_WITH_EVIDENCE,
}


class Refusal(Exception):
    def __init__(self, message: str, code: str, next_step: str | None = None, detail: str | None = None):
        self.code = code
        self.detail = detail
        self.next_step = next_step or NEXT_STEP.get(code, "see the reason above")
        super().__init__(message)


def read_regular_text(path) -> str:
    """The UTF-8 text of `path`, which must be a regular file: a symlink or any other kind of file is an
    `OSError`. The file is opened without following a symlink or blocking, and the kind is checked on the
    descriptor that is read."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(path))
        data = b""
        while chunk := os.read(fd, 1 << 16):
            data += chunk
    finally:
        os.close(fd)
    return data.decode("utf-8")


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


def _member_paths(ws: Path) -> tuple[dict, list[str]] | None:
    """The manifest in ws and the real paths of the member worktrees it lists, or None when it has none."""
    try:
        data = json.loads((ws / "manifest.json").read_text())
    except (OSError, ValueError, RecursionError):
        return None
    members = data.get("members") if isinstance(data, dict) else None
    if not isinstance(members, list):
        return None
    paths = [m.get("worktree_path") if isinstance(m, dict) else None for m in members]
    return data, [os.path.realpath(wp) for wp in paths if isinstance(wp, str) and wp]


def find_workspace(top: Path) -> tuple[Path, dict] | None:
    """The workspace holding the checkout whose git top level is top: its parent, listing top as a member."""
    found = _member_paths(top.parent)
    if found is not None and str(top) in found[1]:
        return top.parent, found[0]
    return None


def workspace_root(repo: str) -> tuple[Path, dict] | None:
    """The workspace repo is the root of: it holds a manifest listing a member worktree directly inside it."""
    root = Path(os.path.realpath(repo))
    found = _member_paths(root)
    if found is not None and any(Path(p).parent == root for p in found[1]):
        return root, found[0]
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
    found = workspace_root(repo)
    if found is not None:
        top = found[0]
    else:
        top = _repo_top(git, repo)
        found = find_workspace(top)
    repokey = hashlib.sha256(str(top).encode()).hexdigest()[:16]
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
    return pl.runs_root / _check(runid, events.RUNID_RE, "runid")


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
        raise Refusal(
            f"cannot take the run lock: {e.strerror}", "symlink" if e.errno == errno.ELOOP else "unsafe-dir"
        ) from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        info = {
            "host": host,
            "pid": os.getpid(),
            "pid_start": _pid_start(os.getpid()),
            "time": now().astimezone(timezone.utc).isoformat(timespec="seconds"),
        }
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps(info).encode())
        yield
    finally:
        os.close(fd)


# -- the event log ----------------------------------------------------------


def _skip_is_another_runs(vault: Path, rel: str, line: int, runid: str | None) -> bool:
    if line < 1:
        return False
    try:
        text = (vault / rel).read_text(encoding="utf-8", errors="replace").split("\n")
        obj = json.loads(text[line - 1])
    except (OSError, ValueError, RecursionError, IndexError):
        return False
    owner = obj.get("runid") if isinstance(obj, dict) else None
    if not isinstance(owner, str):
        return False
    return runid is None or owner != runid


def _read_log(vault: Path, runid: str):
    """The run's events and the skipped lines it cannot account for: not another run's, not acknowledged."""
    try:
        found, skips = events.read_events(vault, run=runid, since_month=events.read_floor_month(runid))
    except OSError:
        raise events.EventRefused("read-failed") from None
    acknowledged = {
        (e["data"]["file"], e["data"]["line"]) for e in found if e["type"].endswith(".line-acknowledged.v1")
    }
    gaps = [
        (rel, line, code)
        for rel, line, code in skips
        if (rel, line) not in acknowledged and not _skip_is_another_runs(vault, rel, line, runid)
    ]
    return found, gaps


def _read(vault: Path, runid: str):
    found, gaps = _read_log(vault, runid)
    for rel, line, code in gaps:
        raise Refusal(
            f"the event log has a line this run cannot account for: {events.printable(rel)}:{line} ({code})",
            "log-gap",
        )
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


def _since(ctx, value: str) -> int:
    return max(0, int((ctx.now() - events.parse_time(value)).total_seconds()))


# -- context ----------------------------------------------------------------


class Ctx:
    def __init__(self, a, git, env, now, runner, hostname, token, annotate=None):
        self.git = git
        self.annotate = annotate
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
        if self.annotate is not None:
            data = {**data, **self.annotate(kind)}
        return events.append_event(
            kind,
            data,
            runid=opened["runid"],
            workspace=opened["workspace"],
            session=opened["session"],
            ritual=opened["ritual"],
            step=step,
            seq=seq,
            branch=branch,
            attempt=attempt,
            spec=opened["spec"],
            task=task,
            host=self.host,
            now=self.now,
            vault_root=self.vault,
            env=self.env,
        )


def _open_runs(ctx: Ctx, pl: Placement) -> list[tuple[dict, str]]:
    """The open runs of this placement. A line the reader skipped is warned about, not fatal: choosing
    a run only lists them, and every command that acts on one re-reads its log and fails closed."""
    try:
        found, skips = events.read_events(ctx.vault)
    except OSError:
        raise events.EventRefused("read-failed") from None
    for rel, line, code in skips:
        print(f"{PROG}: warning: skipped {events.printable(rel)}:{line} {code}", file=sys.stderr)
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


def list_open_runs(ctx: Ctx, repo: str, *, holders: bool = False) -> list[dict]:
    """The open runs of the placement `repo` is in, oldest run id first, as {run, ritual, spec, since_seconds}
    (seconds since the run's last event); with `holders`, each also names its `holder` host and whether this
    host holds it (`held_here`). Reads only: a skipped log line is warned about on stderr, as `status` does, and
    every command that then acts on a run re-reads its log and fails closed."""
    pl = _place(ctx.git, repo, ctx.env)
    rows = []
    for o, last in _open_runs(ctx, pl):
        row = {"run": o["runid"], "ritual": o["ritual"], "spec": o["spec"], "since_seconds": _since(ctx, last)}
        if holders:
            row.update(holder=_holder(ctx, pl, o), held_here=_held_here(ctx, pl, o))
        rows.append(row)
    return rows


def _choose(ctx: Ctx, pl: Placement, run_arg: str | None, gaps_ok: bool = False) -> RunState:
    read = (lambda v, r: _read_log(v, r)[0]) if gaps_ok else _read
    if run_arg is not None:
        runid = _check(run_arg, events.RUNID_RE, "--run")
        state = RunState(read(ctx.vault, runid))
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
    return RunState(read(ctx.vault, candidates[0][0]["runid"]))


def _holder(ctx: Ctx, pl: Placement, opened: dict | None) -> str | None:
    """The host holding the run, or None when the workspace is ownerless."""
    if pl.kind == "workspace":
        if "owner" not in pl.manifest:
            return None
        owner = pl.manifest["owner"]
        return owner if isinstance(owner, str) and owner else "an unreadable owner"
    return opened["source"][len("craft/") :]


def _held_here(ctx: Ctx, pl: Placement, opened: dict) -> bool:
    """Whether this host holds the run, as _assert_holder judges it; a host identity it cannot read holds nothing."""
    holder = _holder(ctx, pl, opened)
    if holder is None:
        return True
    try:
        here = events.declared_host_name(ctx.env) if pl.kind == "workspace" else ctx.host
    except events.EventRefused:
        return False
    return here == holder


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
            "runid": runid,
            "spec": opened["spec"],
            "host": ctx.host,
            "workspace": pl.workspace,
            "placement": pl.kind,
            "created_at": ctx.now().astimezone(timezone.utc).isoformat(timespec="seconds"),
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


def _refuse_symlinks_under(root: Path) -> None:
    """Refuse a symlink anywhere under the run root, so no file read from it can resolve elsewhere."""
    for here, dirs, files in os.walk(root, followlinks=False):
        for name in (*dirs, *files):
            if os.path.islink(os.path.join(here, name)):
                raise Refusal(f"{os.path.join(here, name)} is a symlink under the run root", "symlink")


# -- commands ---------------------------------------------------------------


def _cmd_open(ctx: Ctx, a) -> int:
    pl = _place(ctx.git, a.repo, ctx.env)
    _check(a.spec, events.NAME_RE, "--spec")
    _check(a.ritual, events.NAME_RE, "--ritual")
    _check(a.session, events.NAME_RE, "--session")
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


def _cmd_acknowledge(ctx: Ctx, a) -> int:
    file = a.file
    if not isinstance(file, str) or not events.PATH_RE.fullmatch(file) or ".." in file.split("/"):
        raise Refusal(f"--file {str(file)[:60]!r} is not a vault-relative event file path", "unsafe-value")
    pl = _place(ctx.git, a.repo, ctx.env)
    state = _choose(ctx, pl, a.run, gaps_ok=True)
    _assert_holder(ctx, pl, state.opened)
    root = _ensure_root(ctx, pl, state.opened)
    with _locked(root, ctx.host, ctx.now):
        found, gaps = _read_log(ctx.vault, state.opened["runid"])
        state = RunState(found)
        if state.closed:
            raise Refusal("the run is closed", "run-closed")
        if a.line < 1 or (file, a.line) not in {(rel, line) for rel, line, _ in gaps}:
            raise Refusal(f"{file}:{a.line} is not a line this run cannot account for", "not-a-gap")
        ctx.emit(
            "line-acknowledged",
            {"file": file, "line": a.line},
            state.opened,
            step=state.step or "acknowledge",
            seq=state.seq,
            branch="run",
            attempt=0,
            task=state.task,
        )
    print(f"acknowledged: {file}:{a.line}")
    return 0


def _parse_names(raw: str, pattern: re.Pattern, what: str) -> list[str]:
    names = [n for n in raw.split(",") if n] if raw else []
    for n in names:
        _check(n, pattern, what)
    if len(set(names)) != len(names):
        raise Refusal(f"{what} repeats a name", "unsafe-value")
    return names


def _step_info(a, step: str, seq: int, branches: list[str], task: str | None) -> dict:
    outcomes = _parse_names(a.outcomes, OUTCOME_RE, "--outcomes")
    success = _parse_names(a.success, OUTCOME_RE, "--success")
    requires = {}
    for item in a.require:
        outcome, _, claims = item.partition("=")
        _check(outcome, OUTCOME_RE, "--require outcome")
        listed = _parse_names(claims.replace("+", ","), CLAIM_RE, "--require claim")
        if not listed:
            raise Refusal(f"--require {outcome} names no claims", "usage")
        requires[outcome] = [*requires.get(outcome, []), *(c for c in listed if c not in requires.get(outcome, []))]
    files_required = {}
    for item in a.require_file:
        outcome, _, names = item.partition("=")
        _check(outcome, OUTCOME_RE, "--require-file outcome")
        listed = _parse_names(names.replace("+", ","), REQUIRED_FILE_RE, "--require-file name")
        if not listed:
            raise Refusal(f"--require-file {outcome} names no files", "usage")
        have = files_required.get(outcome, [])
        files_required[outcome] = [*have, *(n for n in listed if n not in have)]
    file_keys = {}
    for item in a.require_key:
        fname, _, keys = item.partition("=")
        _check(fname, REQUIRED_FILE_RE, "--require-key file")
        listed = _parse_names(keys.replace("+", ","), KEY_RE, "--require-key key")
        if not listed:
            raise Refusal(f"--require-key {fname} names no keys", "usage")
        have = file_keys.get(fname, [])
        file_keys[fname] = [*have, *(k for k in listed if k not in have)]
    file_checks = {}
    for item in a.check_file:
        fname, _, module = item.partition("=")
        _check(fname, REQUIRED_FILE_RE, "--check-file file")
        _check(module, CHECK_MODULE_RE, "--check-file module")
        file_checks[fname] = module
    clean_allow = []
    for entry in a.clean_allow:
        if not entry or entry.startswith("-") or "\0" in entry or "\\" in entry or ".." in Path(entry).parts:
            raise Refusal(f"--clean-allow {entry[:60]!r} is not a safe path", "unsafe-value")
        if entry not in clean_allow:
            clean_allow.append(entry)
    for name in success:
        if name not in outcomes:
            raise Refusal(f"success outcome {name} is not among --outcomes", "usage")
    for name in [*requires, *files_required]:
        if name not in success:
            raise Refusal(f"--require names {name}, which is not a success outcome", "usage")
    info = {
        "seq": seq,
        "step": step,
        "task": task,
        "branches": branches,
        "outcomes": outcomes,
        "success_outcomes": success,
        "evidence_required": requires,
    }
    if clean_allow:
        info["clean_allow"] = clean_allow
    if files_required:
        info["files_required"] = files_required
    if file_keys:
        info["file_keys"] = file_keys
    if file_checks:
        info["file_checks"] = file_checks
    return info


def _step_hash(info: dict) -> str:
    return events.short_hash(json.dumps(info, sort_keys=True, separators=(",", ":")).encode())


def _cmd_begin(ctx: Ctx, a) -> int:
    step = _check(a.step, STEP_RE, "--step")
    branches = _parse_names(a.branches, STEP_RE, "--branches") or ["worker"]
    if a.task is not None:
        _check(a.task, events.NAME_RE, "--task")

    def run(pl, root, state):
        if state.closed:
            raise Refusal("the run is closed", "run-closed")
        open_branches = [n for n, b in state.branches.items() if b.open]
        if open_branches:
            raise Refusal(f"branches with an open attempt: {' '.join(sorted(open_branches))}", "attempt-open")
        seq = state.seq + 1
        info = _step_info(a, step, seq, branches, a.task)
        step_parts = [STEPS_DIR, f"{seq:04d}-{step}"]
        _scrub_clean(step, "step")
        for b in branches:
            _scrub_clean(b, "branch")
            _scrub_clean(_rel([*step_parts, b, "attempt-1"], REPORT_FILE), "path")
        opened = state.opened
        landed = []
        try:
            ctx.emit(
                "step-entered",
                {"stepsha": _step_hash(info)},
                opened,
                step=step,
                seq=seq,
                branch="all",
                attempt=0,
                task=a.task,
            )
            landed.append(f"step-entered for seq {seq}")
            for b in branches:
                ctx.emit("attempt-started", {}, opened, step=step, seq=seq, branch=b, attempt=1, task=a.task)
                landed.append(f"attempt-started for {b}")
        except events.EventRefused as e:
            if not landed:
                raise
            raise Refusal(
                f"{e.reason}; the log already holds {', '.join(landed)}",
                e.code,
                "run check --context resume --attempt 1 for each branch named above, "
                "then begin the step again; it takes the next seq",
            ) from None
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
        if b.verdicts[b.last]["data"]["verdict"] == "valid" and not a.again:
            raise Refusal(f"branch {branch} attempt {b.last} is valid", "attempt-valid")
        _refuse_symlinks_under(root)
        info = None
        if _load_step(root, state) is None:
            if not a.outcomes:
                raise Refusal(
                    "the step folder holds no readable step.json and retry was given no --outcomes", "step-file-missing"
                )
            info = _step_info(a, state.step, state.seq, list(state.branches), state.task)
            recorded = state.entered["data"].get("stepsha")
            if recorded is not None and recorded != _step_hash(info):
                raise Refusal(
                    "the arguments rebuild a step.json that differs from the one begin recorded", "step-mismatch"
                )
        attempt = b.last + 1
        parts = _attempt_parts(state, branch, attempt)
        ctx.emit(
            "attempt-started",
            {},
            state.opened,
            step=state.step,
            seq=state.seq,
            branch=branch,
            attempt=attempt,
            task=state.task,
        )
        d = _mkdir_inside(root, parts)
        if info is not None:
            _atomic_write(d.parents[1], STEP_FILE, (json.dumps(info, indent=2) + "\n").encode())
        print(f"seq: {state.seq}")
        print(f"branch: {branch} attempt: {attempt} dir: {d}")
        return 0

    return _with_run(ctx, a, run)


def _cmd_put(ctx: Ctx, a) -> int:
    if a.kind not in PUT_KINDS:
        raise Refusal(f"--kind {a.kind[:40]!r} is not one of {' '.join(PUT_KINDS)}", "bad-kind")
    branch = _check(a.branch, STEP_RE, "--branch")
    if a.text is not None and not a.text:
        raise Refusal("--text is empty", "usage")
    limit = REPORT_MAX_BYTES if a.kind == "report" else FULL_MAX_BYTES
    if a.text is None:
        data = ctx.stdin.read(limit + 1)
        if not data:
            raise Refusal("nothing on stdin to write", "usage")
    else:
        data = a.text.encode("utf-8", "surrogateescape")
        if not data.endswith(b"\n"):
            data += b"\n"
    if len(data) > limit:
        raise Refusal(f"the {a.kind} is over {limit} bytes", "too-large")

    def run(pl, root, state):
        if state.closed:
            raise Refusal("the run is closed", "run-closed")
        b = state.branches.get(branch)
        if state.seq != a.seq or b is None or not b.open or b.last != a.attempt:
            raise Refusal(f"step {a.seq} branch {branch} attempt {a.attempt} is not the open attempt", "stale-attempt")
        d = _mkdir_inside(root, _attempt_parts(state, branch, a.attempt))
        if a.kind == "report":
            _validate_report(data, _load_step(root, state), d)
        target = _atomic_write(d, PUT_KINDS[a.kind], data)
        print(f"{PROG}: wrote {target}")
        return 0

    return _with_run(ctx, a, run)


class _TooLarge(Exception):
    pass


_UNREADABLE = (ValueError, RecursionError, OSError)


def _read_regular(path: Path, limit: int | None = None) -> bytes | None:
    """The file's bytes, None when it is absent or not a regular file; raises _TooLarge past limit."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks = []
        size = 0
        while chunk := os.read(fd, 1 << 20):
            chunks.append(chunk)
            size += len(chunk)
            if limit is not None and size > limit:
                raise _TooLarge()
        return b"".join(chunks)
    finally:
        os.close(fd)


def _load_step(root: Path, state: RunState) -> dict | None:
    try:
        raw = _read_regular(root.joinpath(STEPS_DIR, f"{state.seq:04d}-{state.step}", STEP_FILE), EVIDENCE_MAX_BYTES)
        info = json.loads(raw) if raw is not None else None
    except (_TooLarge, *_UNREADABLE):
        return None
    return info if isinstance(info, dict) else None


def _str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _validate_report(raw: bytes, step: dict | None, attempt_dir: Path) -> dict:
    """The parsed report, or a Refusal whose code says what is wrong with it."""
    try:
        return _validate_report_body(raw, step, attempt_dir)
    except _UNREADABLE:
        raise Refusal("the report could not be parsed or checked", "report-unreadable") from None


def _check_listed_file(attempt_dir: Path, f: str) -> None:
    """Refuse unless f names a regular file inside the attempt folder reached through no symlink.

    f is a path relative to the attempt folder, or a full path that starts with the attempt folder's own
    path. A full path is compared as text and cut to its relative part, so the walk below, which refuses
    `..`, `.` and every symlink on the way, judges both forms the same way."""
    if os.path.isabs(f) and Path(f).is_relative_to(attempt_dir):
        f = str(Path(f).relative_to(attempt_dir))
    parts = Path(f).parts
    if os.path.isabs(f) or not parts or ".." in parts or "." in parts:
        raise Refusal(f"file {f[:60]!r} is not inside the attempt folder", "file-outside-attempt")
    cur = attempt_dir
    for part in parts:
        cur = cur / part
        try:
            st = os.lstat(cur)
        except (FileNotFoundError, NotADirectoryError):
            raise Refusal(f"file {f[:60]!r} does not exist in the attempt folder", "file-missing") from None
        if stat.S_ISLNK(st.st_mode):
            raise Refusal(f"file {f[:60]!r} is or sits under a symlink", "symlink")
    if not stat.S_ISREG(st.st_mode):
        raise Refusal(f"file {f[:60]!r} is not a regular file", "file-not-regular")


def remedy_for(code: str, check_modules=()) -> str | None:
    """What to change after an attempt failed with `code`: this module's own next step for a report it refused, else
    the `REMEDIES` entry of the step's file-check module that refused the file, else None. Every value is the code's
    own words, never text read from the attempt."""
    if code in NEXT_STEP:
        return NEXT_STEP[code]
    for module in check_modules:
        if not CHECK_MODULE_RE.fullmatch(module):
            continue
        try:
            remedies = getattr(importlib.import_module(module), "REMEDIES", {})
        except ImportError:
            continue
        if isinstance(remedies.get(code), str):
            return remedies[code]
    return None


def _run_file_check(path: Path, module: str) -> None:
    """Refuse with the check's own reason-code when the scripts-directory module `module`'s `check_file` says the
    file does not hold; a code that is not code-shaped is reported as file-check-failed."""
    if not CHECK_MODULE_RE.fullmatch(module):
        raise Refusal(f"the file check {module[:40]!r} is not a module name", "unsafe-value")
    try:
        check = importlib.import_module(module).check_file
        found = (
            check(path, run_dir=path.parents[4]) if "run_dir" in inspect.signature(check).parameters else check(path)
        )
    except (ImportError, AttributeError):
        raise Refusal(f"the file check {module} could not be loaded", "file-check-unavailable") from None
    if found is None:
        return
    code, reason = found
    code = code if isinstance(code, str) and CHECK_CODE_RE.fullmatch(code) else "file-check-failed"
    message = f"{path.name} does not hold: {str(reason)[:300]}"
    detail = events.printable(criterion_gate.scrub_credential_shaped(message), events.DETAIL_MAX)
    raise Refusal(message, code, detail=detail)


def _check_required_file(attempt_dir: Path, name: str, keys: list[str] = ()) -> None:
    """Refuse unless the step's required file is in the attempt folder and, when it is JSON, holds an object
    whose `keys` are each a non-empty string."""
    _check_listed_file(attempt_dir, name)
    if not name.endswith(".json"):
        return
    try:
        raw = _read_regular(attempt_dir / name, REPORT_MAX_BYTES)
        doc = json.loads(raw) if raw is not None else None
        ok = isinstance(doc, dict)
    except (_TooLarge, *_UNREADABLE):
        ok = False
    if not ok:
        raise Refusal(f"required file {name[:60]!r} is not one JSON object", "file-malformed")
    for key in keys:
        if not isinstance(doc.get(key), str) or not doc[key].strip():
            raise Refusal(f"required file {name[:60]!r} has no non-empty string {key}", "file-malformed")


def _validate_report_body(raw: bytes, step: dict | None, attempt_dir: Path) -> dict:
    if step is None:
        raise Refusal("the step folder holds no readable step.json", "step-file-missing")
    try:
        report = json.loads(raw)
    except ValueError:
        raise Refusal("the report is not JSON", "report-not-json") from None
    if not isinstance(report, dict) or set(report) != REPORT_KEYS:
        raise Refusal(
            f"the report must be an object with exactly the keys {' '.join(sorted(REPORT_KEYS))}", "report-shape"
        )
    if report["outcome"] not in step.get("outcomes", []):
        raise Refusal(
            f"outcome {str(report['outcome'])[:40]!r} is not one of {' '.join(step.get('outcomes', []))}",
            "outcome-unknown",
        )
    summary = report["summary"]
    if not isinstance(summary, str) or not summary.strip():
        raise Refusal("the summary is empty", "summary-empty")
    decision = report["decision"]
    if decision is not None:
        if not (
            isinstance(decision, dict)
            and set(decision) == {"question", "options", "recommendation"}
            and isinstance(decision["question"], str)
            and decision["question"].strip()
            and _str_list(decision["options"])
            and isinstance(decision["recommendation"], str)
        ):
            raise Refusal("decision must be null or {question, options, recommendation}", "decision-shape")
        if len(decision["options"]) < 2:
            raise Refusal("a decision needs at least two options", "decision-options-few")
        if decision["recommendation"] not in decision["options"]:
            raise Refusal("the recommendation is not one of the options", "recommendation-not-an-option")
    files = report["files"]
    if not _str_list(files):
        raise Refusal("files must be a list of paths", "files-shape")
    for f in files:
        _check_listed_file(attempt_dir, f)
    for name in step.get("files_required", {}).get(report["outcome"], []):
        _check_required_file(attempt_dir, name, step.get("file_keys", {}).get(name, []))
        module = step.get("file_checks", {}).get(name)
        if module is not None:
            _run_file_check(attempt_dir / name, module)
    if not _str_list(report["evidence"]):
        raise Refusal("evidence must be a list of claim names", "evidence-shape")
    for claim in report["evidence"]:
        if claim not in evidence.CLAIMS:
            raise Refusal(
                f"evidence names {claim[:40]!r}; the claims are {' '.join(evidence.CLAIMS)}", "evidence-claim-unknown"
            )
    return report


def _check_evidence(ctx: Ctx, a, report: dict, step: dict, attempt_dir: Path) -> None:
    """Refuse unless every claim the report lists rests on evidence.py's files for this checkout.

    The report must also list the claims step.json requires for its outcome (only success outcomes have any).
    A report that lists no claim needs no checkout, so it is judged the same from a camp workspace root.
    """
    outcome = report["outcome"]
    listed = report["evidence"]
    required = step.get("evidence_required", {}).get(outcome, [])
    absent = [c for c in required if c not in listed]
    if absent:
        raise Refusal(f"the report leaves out required claims: {' '.join(absent)}", "evidence-missing")
    if not listed:
        return
    top = _repo_top(ctx.git, a.repo)
    r = ctx.git(["rev-parse", "HEAD"], top)
    head = r.stdout.strip() if r.returncode == 0 else ""
    r = ctx.git(["symbolic-ref", "--short", "-q", "HEAD"], top)
    branch = r.stdout.strip() if r.returncode == 0 else ""
    for claim in listed:
        try:
            raw = _read_regular(attempt_dir / EVIDENCE_DIR / f"{claim}.json", EVIDENCE_MAX_BYTES)
            ev = json.loads(raw) if raw is not None else None
        except (_TooLarge, *_UNREADABLE):
            ev = None
        keys = evidence.CLEAN_EVIDENCE_KEYS if claim == "clean" else evidence.EVIDENCE_KEYS
        if not (
            isinstance(ev, dict)
            and set(ev) == keys
            and ev["claim"] == claim
            and isinstance(ev["ok"], bool)
        ):
            raise Refusal(f"no evidence.py file for {claim}", "evidence-missing")
        if not ev["ok"]:
            raise Refusal(f"the evidence for {claim} shows it does not hold", "evidence-contradicts-report")
        if not isinstance(ev["repo"], str) or os.path.realpath(ev["repo"]) != str(top):
            raise Refusal(f"the {claim} evidence was taken in another repository", "evidence-contradicts-report")
        if ev["branch"] != branch:
            raise Refusal(
                f"the {claim} evidence names branch {str(ev['branch'])[:40]!r}, the checkout is on {branch[:40]!r}",
                "evidence-contradicts-report",
            )
        if ev["head"] != head:
            raise Refusal(
                f"the {claim} evidence was taken at {str(ev['head'])[:12]}, the checkout is at {head[:12]}",
                "evidence-contradicts-report",
            )
        if claim == "clean":
            allow = ev["allow"]
            if not _str_list(allow):
                raise Refusal("the clean evidence carries no allow list", "evidence-missing")
            permitted = step.get("clean_allow", [])
            wide = [e for e in allow if not any(e == p or (p.endswith("/") and e.startswith(p)) for p in permitted)]
            if wide:
                raise Refusal(
                    f"the clean evidence allowed {len(wide)} path(s) the step does not: "
                    f"{events.printable(wide[0], 60)}",
                    "clean-allow-too-wide",
                )


def _judge_report(
    ctx: Ctx, a, root: Path, state: RunState, attempt_dir: Path, context: str
) -> tuple[str, str, bytes | None, str | None]:
    """Verdict, reason-code, report bytes and detail for an attempt's report. The detail is the step's file check's
    own refusal message, scrubbed and printable, and None for every other verdict."""
    try:
        raw = _read_regular(attempt_dir / REPORT_FILE, REPORT_MAX_BYTES)
    except _TooLarge:
        return "failed", "report-unreadable", None, None
    if raw is None:
        return ("interrupted" if context == "resume" else "failed"), "report-missing", None, None
    step = _load_step(root, state)
    try:
        report = _validate_report(raw, step, attempt_dir)
        _check_evidence(ctx, a, report, step, attempt_dir)
    except Refusal as r:
        return "failed", r.code, raw, r.detail
    except _UNREADABLE:
        return "failed", "report-unreadable", raw, None
    return "valid", "report-present", raw, None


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
        if a.attempt != b.last:
            raise Refusal(
                f"attempt {a.attempt} of branch {branch} is not its newest attempt ({b.last})", "stale-attempt"
            )
        if not b.open:
            raise Refusal(f"branch {branch} attempt {b.last} already has a verdict", "attempt-not-open")
        parts = _attempt_parts(state, branch, b.last)
        attempt_dir = root.joinpath(*parts)
        if any(os.path.islink(root.joinpath(*parts[: i + 1])) for i in range(len(parts))):
            raise Refusal(f"{attempt_dir} is or sits under a symlink", "symlink")
        _refuse_symlinks_under(root)
        verdict, reason, report, detail = _judge_report(ctx, a, root, state, attempt_dir, a.context)
        data = {"verdict": verdict, "reason": reason}
        if detail is not None:
            data["detail"] = detail
        if report is not None:
            data["reportpath"] = _rel(parts, REPORT_FILE)
            data["reportsha"] = events.short_hash(report)
        if not a.dry_run:
            ctx.emit(
                "attempt-verdict",
                data,
                state.opened,
                step=state.step,
                seq=state.seq,
                branch=branch,
                attempt=b.last,
                task=state.task,
            )
        print(f"branch: {branch} attempt: {b.last}")
        print(f"verdict: {verdict}")
        print(f"reason: {reason}")
        if verdict != "valid":
            print(f"next: {VERDICT_NEXT.get(reason, RETRY_NEXT)}")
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
        listing = list_open_runs(ctx, a.repo, holders=True)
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
        print(
            json.dumps(
                {
                    "run": runid,
                    "spec": state.opened["spec"],
                    "placement": pl.kind,
                    "state": "closed" if state.closed else "open",
                    "seq": state.seq,
                    "step": state.step,
                    "run_dir_present": present,
                    "branches": branches,
                }
            )
        )
        return 0
    print(
        f"run: {runid} spec: {state.opened['spec']} placement: {pl.kind} state: {'closed' if state.closed else 'open'}"
    )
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
    """True when root is a directory to remove, False when it is absent; refuses a symlink, a
    directory outside the runs root and one whose run.json names another run. A run.json that is
    missing or unreadable does not make the folder another run's: it is this run's cache."""
    if not os.path.lexists(root):
        return False
    real_root = Path(os.path.realpath(pl.runs_root))
    if root.is_symlink() or Path(os.path.realpath(root)).parent != real_root:
        raise Refusal(f"{root} does not resolve to a run directory under {real_root}", "outside-runs-root")
    try:
        named = json.loads((root / "run.json").read_text()).get("runid")
    except (OSError, ValueError, RecursionError, AttributeError):
        named = None
    if isinstance(named, str) and named != runid:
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
    lock = (
        _locked(root, ctx.host, ctx.now) if os.path.isdir(root) and not root.is_symlink() else contextlib.nullcontext()
    )
    with lock:
        state = RunState(_read(ctx.vault, runid))
        if state.closed:
            raise Refusal("the run is already closed", "run-closed")
        ctx.emit(
            "run-closed",
            {"outcome": a.outcome},
            state.opened,
            step=state.step or "close",
            seq=state.seq,
            branch="run",
            attempt=0,
            task=state.task,
        )
        removed = False
        if present:
            try:
                shutil.rmtree(root)
            except OSError as e:
                raise Refusal(
                    f"the run is closed in the log, but its folder {root} could not be removed ({e.strerror}) "
                    "and was left in place",
                    "folder-failed",
                    "nothing more is needed for the run; remove the folder by hand if it matters",
                ) from None
            removed = True
    print(f"run: {runid} closed ({a.outcome})")
    print(f"run-dir: {'removed' if removed else 'left in place'} {root}")
    return 0


# -- entry ------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("open", "begin", "retry", "put", "check", "acknowledge", "status", "close", "path"):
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
            s.add_argument("--require-file", action="append", default=[])
            s.add_argument("--require-key", action="append", default=[])
            s.add_argument("--check-file", action="append", default=[])
            s.add_argument("--clean-allow", action="append", default=[])
        if name in ("retry", "put", "check"):
            s.add_argument("--branch", required=True)
        if name == "retry":
            s.add_argument("--outcomes", default="")
            s.add_argument("--success", default="")
            s.add_argument("--require", action="append", default=[])
            s.add_argument("--require-file", action="append", default=[])
            s.add_argument("--require-key", action="append", default=[])
            s.add_argument("--check-file", action="append", default=[])
            s.add_argument("--clean-allow", action="append", default=[])
            s.add_argument("--again", action="store_true")
        if name == "acknowledge":
            s.add_argument("--file", required=True)
            s.add_argument("--line", required=True, type=int)
        if name == "put":
            s.add_argument("--seq", required=True, type=int)
            s.add_argument("--attempt", required=True, type=int)
            s.add_argument("--kind", required=True)
            s.add_argument("--text")
        if name == "check":
            s.add_argument("--context", required=True)
            s.add_argument("--attempt", required=True, type=int)
            s.add_argument("--dry-run", action="store_true")
        if name == "status":
            s.add_argument("--json", action="store_true")
        if name == "close":
            s.add_argument("--outcome", default="completed")
    return p


COMMANDS = {
    "open": _cmd_open,
    "begin": _cmd_begin,
    "retry": _cmd_retry,
    "put": _cmd_put,
    "check": _cmd_check,
    "acknowledge": _cmd_acknowledge,
    "status": _cmd_status,
    "close": _cmd_close,
    "path": _cmd_path,
}


def read_run(ctx: Ctx, repo: str, run_arg: str | None):
    """(placement, run root, RunState, gaps) of the run `run_arg` names, or of the one open run here.

    The lines the log holds that this run cannot account for come back as `gaps` ((file, line, reason-code)
    triples) instead of refusing, so a caller that drives the run can say what it will not act on."""
    pl = _place(ctx.git, repo, ctx.env)
    runid = _choose(ctx, pl, run_arg, gaps_ok=True).opened["runid"]
    found, gaps = _read_log(ctx.vault, runid)
    return pl, _run_root(pl, runid), RunState(found), gaps


def main(
    argv=None, *, git=_git, stdin=None, now=None, env=None, runner=None, hostname=None, token=None, annotate=None
) -> int:
    try:
        try:
            a = _parser().parse_args(sys.argv[1:] if argv is None else argv)
        except (argparse.ArgumentError, SystemExit):
            raise Refusal("bad arguments", "usage")
        ctx = Ctx(
            a,
            git,
            os.environ if env is None else env,
            now or (lambda: datetime.now(timezone.utc)),
            runner,
            hostname,
            token or (lambda: secrets.token_hex(3)),
            annotate,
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
