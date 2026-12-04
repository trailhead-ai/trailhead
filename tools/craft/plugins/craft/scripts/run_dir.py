#!/usr/bin/env python3
"""Per-task run directory: where it lives, creating it, writing and validating
the reports in it, resume marks, and removing it.

    run_dir.py path   --task T --repo R
    run_dir.py ensure --task T --repo R [--holder-pid N]
    run_dir.py put    --task T --repo R [--child C] --kind K [--text REPORT]   (report on stdin)
    run_dir.py check  --task T --repo R [--child C] --kind K
    run_dir.py marks  --task T --repo R
    run_dir.py remove --task T --repo R

Placement. Inside a camp workspace (the parent of the checkout's git top level
holds a manifest.json whose members[].worktree_path real-paths to that top
level) the directory is <workspace>/craft-runs/<task>/, outside every member
worktree, so it goes with the workspace. Anywhere else it is
<cache>/craft/runs/<key>/<task>/ where <cache> is $XDG_CACHE_HOME (absolute)
else ~/.cache and <key> is the first 32 hex digits of the SHA-256 of the
repository root's real path. path and ensure print "run-dir: <path>" and
"placement: workspace|cache".

ensure   creates the directory 0700 (parents 0700), reuses an existing one,
         refuses a symlink or a directory not owned by the user or writable by
         group or others, and takes a lock file (.lock) naming the holder (host,
         pid, process start, time). A live holder other than --holder-pid
         (default: the parent process) is refused with run-held; a lock whose
         process is gone is taken over; a lock from another host counts as live.
         A cache-placed ensure also removes cache-placed task directories whose
         newest file is older than SWEEP_AGE_SECONDS and that hold no live lock (the
         directory being ensured holds this holder's lock by then).
put      writes stdin, or the --text argument when given (stdin is then not read; a
         missing final newline is added; empty text is refused as usage), to
         <run-dir>/[<child>/]<kind>.md (.json for evidence-*), atomically, 0600,
         refusing any symlink on the path. --text is for a caller that can run one
         command and write no file, so it has no stdin to fill. The directory must
         already exist. Kinds: build gate prover start evidence-committed
         evidence-pushed evidence-clean.
check    validates that file. Report head: leading "Key: value" lines, the first
         of which must be Status (Verdict for gate) holding one of the kind's
         outcomes; an optional Evidence line names evidence files by kind
         (evidence-clean) or by path (which must resolve inside the run
         directory). Each kind then needs its sections (## Heading with a
         non-empty body). Evidence listed must agree: its claim matches, and
         its ok is true when the report claims a success outcome; a success
         build report must list evidence-committed and evidence-clean.
         Exit 0 valid; 1 invalid.
marks    prints "marks:" then one line per step, "<[child/]kind> done" or
         "<[child/]kind> not-done <code>", for start prover build gate at the task
         level and prover build gate per child directory. A step is done when its
         report validates and every evidence file it lists names the checkout's
         current HEAD. A missing run directory prints "marks: none". Exit 0.
remove   cache-placed: deletes the task directory, refusing a path that does not
         resolve to <cache>/craft/runs/<key>/<task>; workspace-placed: does
         nothing and says so.

Exit 2 is a refusal with "reason-code: <code>" on stderr; check's exit 1 prints
the same line. Codes: unsafe-value, bad-kind, not-a-repo, unsafe-dir, symlink,
no-run-dir, run-held, outside-runs-root, usage; check: missing-report,
symlinked-report, empty-report, missing-head, unknown-outcome, missing-section,
evidence-missing, evidence-outside-run-dir, evidence-unreadable,
evidence-contradicts-report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

PROG = "run_dir.py"
GIT_TIMEOUT_SECONDS = 30.0
SWEEP_AGE_SECONDS = 7 * 24 * 3600
LOCK_NAME = ".lock"
WORKSPACE_RUNS_DIR = "craft-runs"

_SAFE_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")
_GIT_ENV_STRIP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")

CHECK_KINDS = ("build", "gate", "prover", "start")
EVIDENCE_CLAIMS = ("committed", "pushed", "clean")
PUT_KINDS = CHECK_KINDS + tuple(f"evidence-{c}" for c in EVIDENCE_CLAIMS)

# kind -> (head key, outcomes, success outcomes, required sections, evidence a success must list)
REPORT_SPEC = {
    "build": (
        "Status",
        ("DONE", "DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED"),
        ("DONE", "DONE_WITH_CONCERNS"),
        ("What I built", "Observation points", "Mutation transcript", "Test-by-mutation matrix"),
        ("evidence-committed", "evidence-clean"),
    ),
    "gate": ("Verdict", ("PASS", "DRIFT", "BLOCKED"), ("PASS",), ("Findings",), ()),
    "prover": (
        "Status",
        ("VALIDATED", "INVALIDATED", "NEEDS_CONTEXT", "BLOCKED"),
        ("VALIDATED",),
        ("Evidence",),
        (),
    ),
    "start": ("Status", ("READY", "NEEDS_CONTEXT", "BLOCKED"), ("READY",), ("Run state",), ()),
}
STEP_ORDER = ("start", "prover", "build", "gate")
CHILD_STEPS = ("prover", "build", "gate")


class Refusal(Exception):
    def __init__(self, message: str, code: str):
        self.code = code
        super().__init__(message)


class Invalid(Refusal):
    pass


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_STRIP}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, env=env, timeout=GIT_TIMEOUT_SECONDS
        )
    except (subprocess.TimeoutExpired, OSError):
        return subprocess.CompletedProcess(args, 124, "", "git unavailable")


def _safe_value(value: str | None, what: str) -> str:
    if value is None or not _SAFE_VALUE.fullmatch(value) or ".." in value:
        raise Refusal(f"{what} {(value or '')[:60]!r} is not a safe name", "unsafe-value")
    return value


def _repo_top(git, repo: str) -> Path:
    p = Path(repo)
    if not p.is_dir():
        raise Refusal(f"--repo {repo[:60]!r} is not a directory", "not-a-repo")
    r = git(["rev-parse", "--show-toplevel"], p)
    if r.returncode != 0 or not r.stdout.strip():
        raise Refusal(f"{repo[:60]!r} is not a git repository", "not-a-repo")
    return Path(os.path.realpath(r.stdout.strip()))


def find_workspace(top: Path) -> Path | None:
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
            return ws
    return None


def _cache_root() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME", "")
    if xdg and os.path.isabs(xdg):
        return Path(xdg)
    return Path.home() / ".cache"


class Placement:
    def __init__(self, kind: str, run_dir: Path, base: Path, parts: list[str], runs_root: Path | None):
        self.kind = kind
        self.run_dir = run_dir
        self.base = base
        self.parts = parts
        self.runs_root = runs_root


def _place(git, repo: str, task: str) -> Placement:
    top = _repo_top(git, repo)
    ws = find_workspace(top)
    if ws is not None:
        return Placement("workspace", ws / WORKSPACE_RUNS_DIR / task, ws, [WORKSPACE_RUNS_DIR, task], None)
    key = hashlib.sha256(str(top).encode()).hexdigest()[:32]
    cache = _cache_root()
    runs_root = cache / "craft" / "runs"
    return Placement("cache", runs_root / key / task, cache, ["craft", "runs", key, task], runs_root)


def _print_placement(pl: Placement) -> None:
    print(f"run-dir: {pl.run_dir}")
    print(f"placement: {pl.kind}")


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
    if not stat.S_ISDIR(st.st_mode):
        raise Refusal(f"{path} is a symlink or not a directory", "unsafe-dir")
    if st.st_uid != os.getuid():
        raise Refusal(f"{path} is not owned by the current user", "unsafe-dir")
    if st.st_mode & 0o022:
        raise Refusal(f"{path} is writable by group or others", "unsafe-dir")


def _ensure_chain(pl: Placement) -> None:
    _mkdirs_0700(pl.base)
    cur = pl.base
    for part in pl.parts:
        cur = cur / part
        try:
            os.mkdir(cur, 0o700)
            os.chmod(cur, 0o700)
        except FileExistsError:
            pass
        _own_dir(cur)


def _pid_start(pid: int) -> int | None:
    try:
        rest = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return int(rest[19])
    except (OSError, IndexError, ValueError):
        return None


def _holder_alive(info: dict) -> bool:
    if info.get("host") != socket.gethostname():
        return True
    pid = info.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    recorded = info.get("pid_start")
    current = _pid_start(pid)
    return not (recorded is not None and current is not None and recorded != current)


def _read_lock(path: Path) -> dict | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = json.loads(os.read(fd, 65536).decode("utf-8", "replace"))
    except ValueError:
        return None
    finally:
        os.close(fd)
    return data if isinstance(data, dict) else None


def _lock_is_live(run_dir: Path) -> bool:
    info = _read_lock(run_dir / LOCK_NAME)
    return info is not None and _holder_alive(info)


def _acquire_lock(run_dir: Path, holder_pid: int) -> None:
    lock = run_dir / LOCK_NAME
    payload = {
        "host": socket.gethostname(),
        "pid": holder_pid,
        "pid_start": _pid_start(holder_pid),
        "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    for _ in range(3):
        try:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            info = _read_lock(lock)
            if info is not None and _holder_alive(info):
                if info.get("host") == socket.gethostname() and info.get("pid") == holder_pid:
                    return
                raise Refusal(
                    f"run held by pid {info.get('pid')} on {info.get('host')} since {info.get('started')}",
                    "run-held",
                )
            try:
                os.unlink(lock)
            except FileNotFoundError:
                pass
            continue
        with os.fdopen(fd, "w") as f:
            json.dump(payload, f)
        return
    raise Refusal("could not take the run lock", "run-held")


def _newest_mtime(root: Path) -> float:
    newest = os.lstat(root).st_mtime
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            try:
                newest = max(newest, os.lstat(os.path.join(dirpath, name)).st_mtime)
            except OSError:
                pass
    return newest


def _owned_real_dir(entry: os.DirEntry) -> bool:
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()


def _sweep(runs_root: Path, now: float) -> None:
    try:
        keys = [e for e in os.scandir(runs_root) if _owned_real_dir(e)]
    except OSError:
        return
    for key in keys:
        try:
            tasks = [e for e in os.scandir(key.path) if _owned_real_dir(e)]
        except OSError:
            continue
        for task in tasks:
            tp = Path(task.path)
            if _lock_is_live(tp):
                continue
            if now - _newest_mtime(tp) > SWEEP_AGE_SECONDS:
                shutil.rmtree(tp, ignore_errors=True)
        try:
            os.rmdir(key.path)
        except OSError:
            pass


def _cmd_ensure(git, now, holder_pid: int, task: str, repo: str) -> int:
    pl = _place(git, repo, task)
    _ensure_chain(pl)
    _acquire_lock(pl.run_dir, holder_pid)
    if pl.runs_root is not None:
        _sweep(pl.runs_root, now())
    _print_placement(pl)
    return 0


def _kind_file(kind: str) -> str:
    return kind + (".json" if kind.startswith("evidence-") else ".md")


def _check_kind(kind: str | None, allowed: tuple[str, ...]) -> str:
    if kind not in allowed:
        raise Refusal(f"--kind {(kind or '')[:40]!r} is not one of {' '.join(allowed)}", "bad-kind")
    return kind


def _target_dir(pl: Placement, child: str | None) -> Path:
    return pl.run_dir / child if child else pl.run_dir


def _require_run_dir(pl: Placement) -> None:
    if not pl.run_dir.is_dir() or pl.run_dir.is_symlink():
        raise Refusal(f"no run directory at {pl.run_dir}", "no-run-dir")
    _own_dir(pl.run_dir)


def _cmd_put(git, stdin, task: str, repo: str, child: str | None, kind: str, text: str | None = None) -> int:
    if text is not None and not text:
        raise Refusal("--text is empty", "usage")
    pl = _place(git, repo, task)
    _require_run_dir(pl)
    directory = _target_dir(pl, child)
    if child:
        try:
            os.mkdir(directory, 0o700)
            os.chmod(directory, 0o700)
        except FileExistsError:
            pass
        _own_dir(directory)
    target = directory / _kind_file(kind)
    if os.path.lexists(target) and (target.is_symlink() or not target.is_file()):
        raise Refusal(f"{target.name} is a symlink or not a regular file", "symlink")
    if text is None:
        data = stdin.read()
    else:
        data = text.encode("utf-8", "surrogateescape")
        if not data.endswith(b"\n"):
            data += b"\n"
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
    print(f"{PROG}: wrote {target}")
    return 0


def _read_regular(path: Path, code: str, what: str) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise Invalid(f"{what} does not exist", code if code.startswith("evidence") else "missing-report")
    except OSError:
        raise Invalid(f"{what} is a symlink or unreadable", code)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Invalid(f"{what} is not a regular file", code)
        chunks = []
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


_HEAD_LINE = re.compile(r"([A-Za-z][A-Za-z_-]*):[ \t]*(.*)")


def _parse_report(text: str) -> tuple[dict[str, str], dict[str, str]]:
    lines = text.splitlines()
    head: dict[str, str] = {}
    i = 0
    while i < len(lines):
        m = _HEAD_LINE.fullmatch(lines[i])
        if not m:
            break
        head.setdefault(m.group(1), m.group(2).strip())
        i += 1
    sections: dict[str, list[str]] = {}
    current = None
    fenced = False
    for line in lines[i:]:
        if line.lstrip().startswith("```"):
            fenced = not fenced
        m = None if fenced else re.fullmatch(r"## (.+?)\s*", line)
        if m:
            current = m.group(1)
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return head, {k: "\n".join(v).strip() for k, v in sections.items()}


def _evidence_ref(run_dir: Path, base: Path, ref: str) -> Path:
    if ref in {f"evidence-{c}" for c in EVIDENCE_CLAIMS}:
        return base / f"{ref}.json"
    real = Path(os.path.realpath(base / ref))
    root = Path(os.path.realpath(run_dir))
    if real == root or root not in real.parents:
        raise Invalid(f"evidence {ref[:60]!r} is outside the run directory", "evidence-outside-run-dir")
    return real


def _validate(run_dir: Path, child: str | None, kind: str) -> list[dict]:
    """Return the evidence objects the report lists; raise Invalid when the report is not valid."""
    base = run_dir / child if child else run_dir
    for d in (run_dir, base):
        if os.path.islink(d):
            raise Invalid(f"{d.name} is a symlink", "symlinked-report")
    path = base / _kind_file(kind)
    raw = _read_regular(path, "symlinked-report", f"{kind} report")
    text = raw.decode("utf-8", "replace")
    if not text.strip():
        raise Invalid(f"{kind} report is empty", "empty-report")
    key, outcomes, success, sections_needed, evidence_needed = REPORT_SPEC[kind]
    head, sections = _parse_report(text)
    if key not in head:
        raise Invalid(f"{kind} report has no {key}: line at the top", "missing-head")
    outcome = head[key].split()[0] if head[key].split() else ""
    if outcome not in outcomes:
        raise Invalid(f"{key} {outcome[:40]!r} is not one of {' '.join(outcomes)}", "unknown-outcome")
    for name in sections_needed:
        if not sections.get(name):
            raise Invalid(f"{kind} report has no non-empty '## {name}' section", "missing-section")
    refs = head.get("Evidence", "").split()
    if outcome in success:
        for needed in evidence_needed:
            if needed not in refs:
                raise Invalid(f"a {outcome} {kind} report must list {needed}", "evidence-missing")
    found = []
    for ref in refs:
        epath = _evidence_ref(run_dir, base, ref)
        try:
            data = json.loads(_read_regular(epath, "evidence-unreadable", f"evidence {ref}").decode("utf-8", "replace"))
        except ValueError:
            raise Invalid(f"evidence {ref[:60]!r} is not JSON", "evidence-unreadable")
        if not isinstance(data, dict) or not isinstance(data.get("claim"), str) or not isinstance(data.get("ok"), bool):
            raise Invalid(f"evidence {ref[:60]!r} has no claim and ok", "evidence-unreadable")
        if ref.startswith("evidence-") and data["claim"] != ref[len("evidence-"):]:
            raise Invalid(f"evidence {ref} holds the claim {data['claim']!r}", "evidence-contradicts-report")
        if outcome in success and not data["ok"]:
            raise Invalid(f"the report says {outcome} but {ref} says ok is false", "evidence-contradicts-report")
        found.append(data)
    return found


def _cmd_check(git, task: str, repo: str, child: str | None, kind: str) -> int:
    pl = _place(git, repo, task)
    try:
        _validate(pl.run_dir, child, kind)
    except Invalid as e:
        print(f"{PROG}: invalid: {e}", file=sys.stderr)
        print(f"{PROG}: reason-code: {e.code}", file=sys.stderr)
        return 1
    print(f"{PROG}: valid")
    return 0


def _current_head(git, top: Path) -> str | None:
    r = git(["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], top)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def _mark(git, top: Path, run_dir: Path, child: str | None, kind: str) -> str:
    step = f"{child}/{kind}" if child else kind
    try:
        evidence = _validate(run_dir, child, kind)
        if evidence:
            head = _current_head(git, top)
            if head is None or any(e.get("head") != head for e in evidence):
                return f"{step} not-done stale-evidence"
    except Invalid as e:
        return f"{step} not-done {e.code}"
    return f"{step} done"


def _cmd_marks(git, task: str, repo: str) -> int:
    pl = _place(git, repo, task)
    if not pl.run_dir.is_dir() or pl.run_dir.is_symlink():
        print("marks: none")
        return 0
    top = _repo_top(git, repo)
    print("marks:")
    for kind in STEP_ORDER:
        print(_mark(git, top, pl.run_dir, None, kind))
    for entry in sorted(os.scandir(pl.run_dir), key=lambda e: e.name):
        if entry.name.startswith(".") or not entry.is_dir(follow_symlinks=False) or not _SAFE_VALUE.fullmatch(entry.name):
            continue
        for kind in CHILD_STEPS:
            print(_mark(git, top, pl.run_dir, entry.name, kind))
    return 0


def _remove_cache_dir(runs_root: Path, target: Path) -> bool:
    """Delete target when it is exactly <runs_root>/<key>/<task>; False when it was already absent."""
    root = Path(os.path.realpath(runs_root))
    if not os.path.lexists(target):
        return False
    if target.is_symlink():
        raise Refusal(f"{target} is a symlink", "outside-runs-root")
    real = Path(os.path.realpath(target))
    if real.parent.parent != root or not real.name or real == root:
        raise Refusal(f"{target} does not resolve to a task directory under {root}", "outside-runs-root")
    shutil.rmtree(real)
    return True


def _cmd_remove(git, task: str, repo: str) -> int:
    pl = _place(git, repo, task)
    if pl.runs_root is None:
        print(f"{PROG}: workspace-placed run directory, nothing to remove")
        return 0
    removed = _remove_cache_dir(pl.runs_root, pl.run_dir)
    print(f"{PROG}: {'removed' if removed else 'already absent'} {pl.run_dir}")
    return 0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("path", "ensure", "put", "check", "marks", "remove"):
        s = sub.add_parser(name, exit_on_error=False)
        s.add_argument("--task", required=True)
        s.add_argument("--repo", required=True)
        if name in ("put", "check"):
            s.add_argument("--child")
            s.add_argument("--kind", required=True)
        if name == "put":
            s.add_argument("--text")
        if name == "ensure":
            s.add_argument("--holder-pid", type=int)
    return p


def _run(argv, git, stdin, now) -> int:
    try:
        a = _parser().parse_args(argv)
    except (argparse.ArgumentError, SystemExit):
        raise Refusal("bad arguments", "usage")
    task = _safe_value(a.task, "--task")
    child = _safe_value(a.child, "--child") if getattr(a, "child", None) is not None else None
    if a.cmd == "path":
        _print_placement(_place(git, a.repo, task))
        return 0
    if a.cmd == "ensure":
        return _cmd_ensure(git, now, a.holder_pid if a.holder_pid else os.getppid(), task, a.repo)
    if a.cmd == "put":
        return _cmd_put(git, stdin, task, a.repo, child, _check_kind(a.kind, PUT_KINDS), a.text)
    if a.cmd == "check":
        return _cmd_check(git, task, a.repo, child, _check_kind(a.kind, CHECK_KINDS))
    if a.cmd == "marks":
        return _cmd_marks(git, task, a.repo)
    return _cmd_remove(git, task, a.repo)


def main(argv: list[str] | None = None, *, git=_git, stdin=None, now=time.time) -> int:
    try:
        return _run(sys.argv[1:] if argv is None else argv, git, stdin or sys.stdin.buffer, now)
    except Refusal as r:
        print(f"{PROG}: reason: {r}", file=sys.stderr)
        print(f"{PROG}: reason-code: {r.code}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
