#!/usr/bin/env python3
"""Evidence a claim rests on: a script checks git and writes the verdict.

    evidence.py committed --repo R --branch B --base SHA --sha SHA [--sha SHA ...]
                          --run-dir D --out F
    evidence.py pushed    --repo R --branch B [--remote NAME]
                          [--attempts N] [--retry-delay S] --run-dir D --out F
    evidence.py clean     --repo R --branch B [--allow PATH ...] --run-dir D --out F

committed   every named SHA is a commit on branch B, reachable from HEAD, and
            strictly after BASE (BASE is an ancestor of it and is not it)
pushed      the remote's branch head, read with `git ls-remote` (never a
            tracking ref), equals the local HEAD. The remote is the branch's
            configured upstream remote (branch.<B>.remote) and no other:
            --remote may only repeat it, and it must be a configured remote
            name, never a path or URL. A branch with no upstream remote is
            refused.
clean       no tracked or untracked change outside the allow list; an allow
            entry is an exact path, or a directory prefix when it ends in "/".
            The evidence file records the list it was taken with as `allow`
            (the only claim whose file has that key), so run_dir.py check can
            hold it to what the step permits.

The evidence file is one JSON object with the keys claim, ok, repo, branch,
head, base, checked_at, detail. It is written to a temp file beside --out,
chmod 0600, then renamed into place. --out must resolve (symlinks followed)
to `steps/<step>/<branch>/attempt-<n>/evidence/<claim>.json` inside --run-dir, the run
root, a directory holding a run.json whose runid has the run-id shape; any other
path, or a file name other than the claim's, is refused.

Exit 0 the claim holds; 1 it does not; 2 fail-closed (nothing written), with
a "reason-code: <code>" line on stderr: out-outside-run-dir, bad-run-dir,
unsafe-value, not-a-repo, bad-ref, remote-unreadable, remote-not-upstream,
remote-not-configured, usage.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import events

PROG = "evidence.py"
GIT_TIMEOUT_SECONDS = 30.0
DEFAULT_ATTEMPTS = 3
DEFAULT_RETRY_DELAY = 1.0
MAX_ATTEMPTS = 10
CLAIMS = ("committed", "pushed", "clean")
#: The keys of every evidence file `_run` writes; run_dir.py accepts a file only with exactly these.
EVIDENCE_KEYS = frozenset({"claim", "ok", "repo", "branch", "head", "base", "checked_at", "detail"})
#: The keys of a `clean` file: the common keys plus the allow list the check ran with.
CLEAN_EVIDENCE_KEYS = EVIDENCE_KEYS | {"allow"}

EVIDENCE_DIR = "evidence"
_EVIDENCE_OUT = r"steps/[^/]+/[^/]+/attempt-[0-9]+/" + EVIDENCE_DIR + r"/{claim}\.json"
_SAFE_REF = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._/-]*")
_SAFE_SHA = re.compile(r"[0-9a-f]{7,64}")
_GIT_ENV_STRIP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")


class Refusal(Exception):
    def __init__(self, message: str, code: str):
        self.code = code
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


def _safe_ref(value: str, what: str) -> str:
    if not _SAFE_REF.fullmatch(value) or ".." in value or "//" in value or value.endswith(("/", ".", ".lock")):
        raise Refusal(f"{what} {value[:60]!r} is not a safe ref name", "unsafe-value")
    return value


def _safe_sha(value: str, what: str) -> str:
    if not _SAFE_SHA.fullmatch(value):
        raise Refusal(f"{what} {value[:60]!r} is not a hex commit id", "unsafe-value")
    return value


def _safe_path(value: str) -> str:
    if not value or value.startswith("-") or "\0" in value or "\\" in value or ".." in Path(value).parts:
        raise Refusal(f"--allow {value[:60]!r} is not a safe path", "unsafe-value")
    return value


def _contained_out(run_dir: str, out: str, claim: str) -> tuple[Path, Path]:
    root = Path(run_dir).resolve()
    if not root.is_dir():
        raise Refusal(f"--run-dir {run_dir[:60]!r} is not a directory", "bad-run-dir")
    try:
        meta = json.loads((root / "run.json").read_text())
    except (OSError, ValueError, RecursionError):
        meta = None
    runid = meta.get("runid") if isinstance(meta, dict) else None
    if not (isinstance(runid, str) and events.RUNID_RE.fullmatch(runid)):
        raise Refusal(f"--run-dir {run_dir[:60]!r} holds no run.json naming a run", "bad-run-dir")
    target = Path(out).resolve()
    if target == root or root not in target.parents:
        raise Refusal(f"--out {out[:60]!r} is not inside --run-dir", "out-outside-run-dir")
    if not re.fullmatch(_EVIDENCE_OUT.format(claim=claim), target.relative_to(root).as_posix()):
        raise Refusal(
            f"--out {out[:60]!r} is not steps/<step>/<branch>/attempt-<n>/{EVIDENCE_DIR}/{claim}.json under --run-dir",
            "out-outside-run-dir",
        )
    return root, target


def _write_atomic(target: Path, payload: dict, replace=os.replace) -> None:
    os.makedirs(target.parent, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".evidence-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def _rev(git, repo: Path, rev: str) -> str | None:
    r = git(["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], repo)
    return r.stdout.strip() if r.returncode == 0 else None


def _is_ancestor(git, repo: Path, a: str, b: str) -> bool:
    return git(["merge-base", "--is-ancestor", a, b], repo).returncode == 0


def _check_committed(git, repo: Path, branch: str, base: str | None, shas: list[str]):
    if not base or not shas:
        raise Refusal("committed needs --base and at least one --sha", "usage")
    base_full = _rev(git, repo, base)
    if base_full is None:
        raise Refusal(f"--base {base!r} is not a commit in this repo", "bad-ref")
    tip = _rev(git, repo, f"refs/heads/{branch}")
    if tip is None:
        raise Refusal(f"branch {branch!r} does not exist locally", "bad-ref")
    problems, passed = [], []
    for sha in shas:
        full = _rev(git, repo, sha)
        if full is None:
            raise Refusal(f"--sha {sha!r} is not a commit in this repo", "bad-ref")
        if not _is_ancestor(git, repo, full, f"refs/heads/{branch}"):
            problems.append(f"{full} is not on branch {branch}")
        elif not _is_ancestor(git, repo, full, "HEAD"):
            problems.append(f"{full} is not reachable from HEAD")
        elif full == base_full or not _is_ancestor(git, repo, base_full, full):
            problems.append(f"{full} is not after base {base_full}")
        else:
            passed.append(full)
    if problems:
        checked = " ".join(passed)
        return False, "; ".join(problems) + (f"; passed: {checked}" if checked else ""), base_full
    return True, "commits on " + branch + " after base: " + " ".join(passed), base_full


def _is_local_url(url: str) -> bool:
    if url.startswith("file:"):
        return True
    if "://" in url:
        return False
    colon, slash = url.find(":"), url.find("/")
    return not (colon > 0 and (slash < 0 or colon < slash))


def _upstream_remote(git, repo: Path, branch: str, requested: str | None) -> str:
    """The branch's configured upstream remote, which `requested` may only repeat."""
    r = git(["config", "--get", f"branch.{branch}.remote"], repo)
    upstream = r.stdout.strip() if r.returncode == 0 else ""
    if not upstream:
        raise Refusal(f"branch {branch!r} has no configured upstream remote", "remote-not-upstream")
    if requested is not None and requested != upstream:
        raise Refusal(
            f"--remote {requested[:60]!r} is not branch {branch!r}'s upstream remote {upstream[:60]!r}",
            "remote-not-upstream",
        )
    if git(["config", "--get", f"remote.{upstream}.url"], repo).returncode != 0:
        raise Refusal(f"upstream remote {upstream[:60]!r} is not a configured remote", "remote-not-configured")
    resolved = git(["remote", "get-url", upstream], repo)
    if resolved.returncode != 0 or _is_local_url(resolved.stdout.strip()):
        raise Refusal(f"upstream remote {upstream[:60]!r} is a local path, not a remote", "remote-local")
    return _safe_ref(upstream, "upstream remote")


def _check_pushed(git, sleep, repo: Path, branch: str, remote: str, attempts: int, delay: float, head: str):
    out = None
    for attempt in range(attempts):
        r = git(["ls-remote", remote, f"refs/heads/{branch}"], repo)
        if r.returncode == 0:
            out = r.stdout
            break
        if attempt + 1 < attempts:
            sleep(delay)
    if out is None:
        raise Refusal(f"remote {remote!r} was unreadable after {attempts} attempts", "remote-unreadable")
    line = next((ln for ln in out.splitlines() if ln.endswith(f"\trefs/heads/{branch}")), None)
    if line is None:
        return False, f"remote {remote} has no branch {branch}"
    remote_head = line.split("\t", 1)[0]
    if remote_head != head:
        return False, f"remote {remote} {branch} is at {remote_head}, local HEAD is {head}"
    return True, f"remote {remote} {branch} is at {head}"


def _check_clean(git, repo: Path, allow: list[str]):
    r = git(["status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"], repo)
    if r.returncode != 0:
        raise Refusal("git status failed", "not-a-repo")
    dirty = []
    for entry in r.stdout.split("\0"):
        if len(entry) < 4:
            continue
        path = entry[3:]
        if any(path == a or (a.endswith("/") and path.startswith(a)) for a in allow):
            continue
        dirty.append(path)
    if dirty:
        return False, "changed outside the allow list: " + " ".join(sorted(dirty))
    return True, "no change outside the allow list"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    p.add_argument("claim", choices=CLAIMS)
    p.add_argument("--repo", required=True)
    p.add_argument("--branch", required=True)
    p.add_argument("--run-dir", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--base")
    p.add_argument("--sha", action="append", default=[])
    p.add_argument("--remote")
    p.add_argument("--allow", action="append", default=[])
    p.add_argument("--attempts", type=int, default=DEFAULT_ATTEMPTS)
    p.add_argument("--retry-delay", type=float, default=DEFAULT_RETRY_DELAY)
    return p


def _run(argv, git, sleep) -> int:
    try:
        a = _parser().parse_args(argv)
    except (argparse.ArgumentError, SystemExit):
        raise Refusal("bad arguments", "usage")
    _, target = _contained_out(a.run_dir, a.out, a.claim)
    branch = _safe_ref(a.branch, "--branch")
    requested = _safe_ref(a.remote, "--remote") if a.remote is not None else None
    shas = [_safe_sha(s, "--sha") for s in a.sha]
    base = _safe_sha(a.base, "--base") if a.base else None
    allow = [_safe_path(p) for p in a.allow]
    if not 1 <= a.attempts <= MAX_ATTEMPTS or a.retry_delay < 0:
        raise Refusal("--attempts or --retry-delay out of range", "usage")

    repo_arg = Path(a.repo)
    if not repo_arg.is_dir():
        raise Refusal(f"--repo {a.repo[:60]!r} is not a directory", "not-a-repo")
    top = git(["rev-parse", "--show-toplevel"], repo_arg)
    if top.returncode != 0:
        raise Refusal(f"{a.repo[:60]!r} is not a git repository", "not-a-repo")
    repo = Path(top.stdout.strip()).resolve()
    head = _rev(git, repo, "HEAD")
    if head is None:
        raise Refusal("repository has no HEAD commit", "bad-ref")

    base_out = base
    if a.claim == "committed":
        ok, detail, base_out = _check_committed(git, repo, branch, base, shas)
    elif a.claim == "pushed":
        remote = _upstream_remote(git, repo, branch, requested)
        ok, detail = _check_pushed(git, sleep, repo, branch, remote, a.attempts, a.retry_delay, head)
    else:
        ok, detail = _check_clean(git, repo, allow)

    payload = {
        "claim": a.claim,
        "ok": ok,
        "repo": str(repo),
        "branch": branch,
        "head": head,
        "base": base_out,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "detail": detail,
    }
    if a.claim == "clean":
        payload["allow"] = allow
    _write_atomic(target, payload)
    print(f"{PROG}: {a.claim} {'holds' if ok else 'does not hold'}: {detail}")
    return 0 if ok else 1


def main(argv: list[str] | None = None, *, git=_git, sleep=time.sleep) -> int:
    try:
        return _run(sys.argv[1:] if argv is None else argv, git, sleep)
    except Refusal as r:
        print(f"{PROG}: reason: {r}", file=sys.stderr)
        print(f"{PROG}: reason-code: {r.code}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
