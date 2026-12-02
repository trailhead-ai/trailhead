#!/usr/bin/env python3
"""Host-wide queue that runs one full test suite at a time.

Parallel workspaces on one host each start a full suite; run together they
starve the machine. Every full-suite command is wrapped in this script so only
one runs per host, and a caller can wait on the result in slices shorter than
the shell tool's ceiling instead of sleep-polling.

Usage:
    suite_queue.py run  --job <dir> [--max-seconds N] -- <command...>
    suite_queue.py wait --job <dir> --timeout <seconds>

Job dir: must exist and be empty. Files written into it:
    pid          the run process's pid
    queued-at    epoch seconds when run started
    started-at   epoch seconds when run took the lock (absent while queued)
    output.log   the command's stdout and stderr (0600)
    exit         JSON, written atomically (0600) when the command ends:
                 code, head, clean, end_head, end_clean, timed_out
                 (head and clean are the values at start; head is null and
                 clean false outside a git work tree)

run takes an exclusive flock on <lock dir>/suite-queue.lock, runs the command
in its own process group, and exits with its code. Past --max-seconds
(default 3600, measured from the command's start) the whole process group is
killed, exit code 124 is recorded with timed_out true, and the lock is
released. The lock fd is close-on-exec, so the command never inherits it.

Lock dir: $CRAFT_SUITE_QUEUE_DIR, else $XDG_CACHE_HOME/craft, else
~/.cache/craft. Created 0700 only when absent (an existing dir's mode is left
alone); a dir not owned by the current user, or a symlinked lock file, is
refused. A lock that cannot be opened is a refusal, never an unshared run.

wait blocks until <job>/exit exists or --timeout seconds pass, then prints:
    done <code> head=<sha> clean=<true|false>   exit <code>
    running for <m>m                            exit 75
    queued behind <job> for <m>m                exit 75
    lost                                        exit 76
clean is true only when the tree was clean at start and at end and HEAD did
not move; a caller accepts a result only when head is the current HEAD and
clean is true. lost means <job>/pid names a dead process and no exit exists.

CRAFT_SUITE_QUEUE=off skips the lock (job files are still written) and run
and wait print "queue: off".

Refusals exit 2 and print to stderr a "reason-code: <code>" line then one
plain sentence. Codes: job-dir-missing, job-dir-used, no-command,
invalid-timeout, lock-dir-unwritable, lock-dir-untrusted.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

LOCK_NAME = "suite-queue.lock"
DEFAULT_MAX_SECONDS = 3600.0
POLL_SECONDS = 0.1
EXIT_RUNNING = 75
EXIT_LOST = 76
EXIT_TIMED_OUT = 124


class Refusal(Exception):
    def __init__(self, code: str, sentence: str):
        super().__init__(sentence)
        self.code = code
        self.sentence = sentence


def _lock_dir(env) -> Path:
    override = env.get("CRAFT_SUITE_QUEUE_DIR")
    if override:
        return Path(override)
    xdg = env.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "craft"
    return Path(env.get("HOME") or os.path.expanduser("~")) / ".cache" / "craft"


def _queue_off(env) -> bool:
    return env.get("CRAFT_SUITE_QUEUE") == "off"


def _positive_number(text: str | None, *, allow_zero: bool) -> float:
    try:
        value = float(text)
    except (TypeError, ValueError):
        value = -1.0
    if value < 0 or (value == 0 and not allow_zero) or value != value or value == float("inf"):
        raise Refusal("invalid-timeout", "Pass a positive number of seconds.")
    return value


def _parse(argv: list[str], flags: set[str]) -> tuple[dict[str, str], list[str]]:
    rest: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, rest = argv[:i], argv[i + 1 :]
    opts: dict[str, str] = {}
    it = iter(argv)
    for arg in it:
        if arg not in flags:
            raise Refusal("no-command", f"Unknown argument {arg}; see the usage in the script's docstring.")
        opts[arg] = next(it, None)
    return opts, rest


def _job_dir(opts: dict[str, str]) -> Path:
    raw = opts.get("--job")
    if not raw or not Path(raw).is_dir():
        raise Refusal("job-dir-missing", "Create the job directory first and pass it with --job.")
    return Path(raw)


def _now() -> float:
    return time.time()


def _git_state(cwd: Path | None = None) -> tuple[str | None, bool]:
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=cwd)
        if head.returncode != 0:
            return None, False
        status = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=cwd)
        return head.stdout.strip(), status.returncode == 0 and not status.stdout.strip()
    except OSError:
        return None, False


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def _write_exit(job: Path, record: dict) -> None:
    tmp = job / ".exit.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(record, f)
    os.replace(tmp, job / "exit")


def _open_lock(env, getuid) -> int:
    d = _lock_dir(env)
    try:
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        owner = d.stat().st_uid
    except OSError:
        raise Refusal("lock-dir-unwritable", f"Make {d} a writable directory or point CRAFT_SUITE_QUEUE_DIR elsewhere.")
    if owner != getuid():
        raise Refusal(
            "lock-dir-untrusted", f"{d} is not owned by you; point CRAFT_SUITE_QUEUE_DIR at a directory you own."
        )
    try:
        return os.open(d / LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise Refusal(
                "lock-dir-untrusted", f"{d / LOCK_NAME} is a symlink; remove it so the queue lock is a plain file."
            )
        raise Refusal("lock-dir-unwritable", f"Make {d} a writable directory or point CRAFT_SUITE_QUEUE_DIR elsewhere.")


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _exit_code(returncode: int) -> int:
    return 128 - returncode if returncode < 0 else returncode


def cmd_run(argv: list[str], env, getuid) -> int:
    opts, command = _parse(argv, {"--job", "--max-seconds"})
    if not command:
        raise Refusal("no-command", "Pass the command to run after --.")
    max_seconds = (
        _positive_number(opts["--max-seconds"], allow_zero=False) if "--max-seconds" in opts else DEFAULT_MAX_SECONDS
    )
    job = _job_dir(opts)
    if any(job.iterdir()):
        raise Refusal("job-dir-used", "Use a new empty job directory; a reused one could replay an old result.")
    _write_private(job / "pid", str(os.getpid()))
    _write_private(job / "queued-at", repr(_now()))

    lock_fd = None
    if _queue_off(env):
        print("queue: off", flush=True)
    else:
        lock_fd = _open_lock(env, getuid)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        os.ftruncate(lock_fd, 0)
        os.write(lock_fd, json.dumps({"job": str(job), "pid": os.getpid(), "started": _now()}).encode())
    try:
        _write_private(job / "started-at", repr(_now()))
        head, clean = _git_state()
        log_fd = os.open(job / "output.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        timed_out = False
        try:
            proc = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=log_fd, stderr=subprocess.STDOUT, start_new_session=True
            )
        except OSError as e:
            os.write(log_fd, f"suite_queue: cannot start command: {e}\n".encode())
            code = 127
        else:
            try:
                proc.wait(timeout=max_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_group(proc)
                proc.wait()
            code = EXIT_TIMED_OUT if timed_out else _exit_code(proc.returncode)
        finally:
            os.close(log_fd)
        end_head, end_clean = _git_state()
        _write_exit(
            job,
            {
                "code": code,
                "head": head,
                "clean": clean,
                "end_head": end_head,
                "end_clean": end_clean,
                "timed_out": timed_out,
            },
        )
        return code
    finally:
        if lock_fd is not None:
            os.close(lock_fd)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read_float(path: Path) -> float | None:
    try:
        return float(path.read_text())
    except (OSError, ValueError):
        return None


def _minutes_since(path: Path) -> int:
    ts = _read_float(path)
    return 0 if ts is None else max(0, int((_now() - ts) // 60))


def _holder(env) -> str:
    try:
        fd = os.open(_lock_dir(env) / LOCK_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return "unknown"
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return str(json.loads(os.pread(fd, 65536, 0) or b"{}").get("job", "unknown"))
        return "unknown"
    except ValueError:
        return "unknown"
    finally:
        os.close(fd)


def _state(job: Path, env) -> tuple[str, int] | None:
    exit_file = job / "exit"
    if exit_file.exists():
        rec = json.loads(exit_file.read_text())
        clean = bool(rec.get("clean")) and bool(rec.get("end_clean")) and rec.get("head") == rec.get("end_head")
        head = rec.get("head") or "none"
        return f"done {rec['code']} head={head} clean={'true' if clean else 'false'}", int(rec["code"])
    pid = _read_float(job / "pid")
    if pid is not None and not _pid_alive(int(pid)):
        return "lost", EXIT_LOST
    return None


def cmd_wait(argv: list[str], env, getuid) -> int:
    opts, extra = _parse(argv, {"--job", "--timeout"})
    timeout = _positive_number(opts.get("--timeout"), allow_zero=True)
    job = _job_dir(opts)
    if _queue_off(env):
        print("queue: off")
    deadline = time.monotonic() + timeout
    while True:
        state = _state(job, env)
        if state:
            print(state[0])
            return state[1]
        if time.monotonic() >= deadline:
            break
        time.sleep(POLL_SECONDS)
    if (job / "started-at").exists():
        print(f"running for {_minutes_since(job / 'started-at')}m")
    else:
        print(f"queued behind {_holder(env)} for {_minutes_since(job / 'queued-at')}m")
    return EXIT_RUNNING


def main(argv: list[str] | None = None, getuid=os.getuid) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    env = os.environ
    try:
        if not argv or argv[0] not in ("run", "wait"):
            raise Refusal("no-command", "Use the run or wait subcommand.")
        return (cmd_run if argv[0] == "run" else cmd_wait)(argv[1:], env, getuid)
    except Refusal as r:
        print(f"reason-code: {r.code}", file=sys.stderr)
        print(r.sentence, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
