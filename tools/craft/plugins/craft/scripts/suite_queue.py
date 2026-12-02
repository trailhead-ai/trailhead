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
    alive        held under an exclusive flock by run from before it queues until
                 it exits (0600); wait reads the lock to tell a dead run from a live one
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

If run receives SIGTERM, SIGHUP or SIGINT it sends the command's process
group SIGTERM, SIGKILL after a 2-second grace, records exit code 128 plus the
signal number (timed_out false) and exits with it, so the next queued suite
never overlaps one that is still running. The command starts with the signal mask run had before it
blocked these signals and with default dispositions, so it receives them
normally. SIGKILL cannot be caught: on Linux
the command is started with a parent-death signal (PR_SET_PDEATHSIG, SIGKILL)
and dies with run, though only the command itself, not processes it spawned.
On macOS there is no such facility, so a SIGKILLed run leaves its suite
running; this is a current limitation.

When the command ends in the foreground, run prints the suite's own output (the
full contents of output.log, which stays on disk as the record), then the line
wait prints for the finished job, and exits with the same code.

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
clean is true. lost means no exit exists and nothing holds the flock on <job>/alive. The
lock is the evidence, not a pid, because a pid means nothing across PID
namespaces. A job without an alive file has not started and is never lost.

CRAFT_SUITE_QUEUE=off skips the lock (job files are still written) and run
and wait print "queue: off".

Refusals exit 2 and print to stderr a "reason-code: <code>" line then one
plain sentence. Codes: job-dir-missing, job-dir-used, no-command,
invalid-timeout, lock-dir-unwritable, lock-dir-untrusted, job-dir-untrusted
(the alive file is a symlink or not owned by you).
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import shutil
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
TERM_GRACE_SECONDS = 2.0
CATCH = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
LIVENESS_NAME = "alive"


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


class _Signalled(Exception):
    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


def _raise_signalled(signum, _frame) -> None:
    for s in CATCH:
        signal.signal(s, signal.SIG_IGN)
    raise _Signalled(signum)


def _signal_group(proc: subprocess.Popen, signum: int) -> None:
    try:
        os.killpg(proc.pid, signum)
    except ProcessLookupError:
        pass


def _kill_group(proc: subprocess.Popen) -> None:
    _signal_group(proc, signal.SIGKILL)


def _terminate_group(proc: subprocess.Popen) -> None:
    _signal_group(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=TERM_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    _kill_group(proc)
    proc.wait()


def _child_setup(mask: set[int]):
    def setup() -> None:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        _die_with_parent()

    return setup


def _die_with_parent() -> None:
    if not sys.platform.startswith("linux"):
        return
    import ctypes

    parent = os.getppid()
    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL, 0, 0, 0)
    if os.getppid() != parent:
        os._exit(1)


def _open_liveness(job: Path) -> int:
    tmp = job / ".alive.tmp"
    fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    os.replace(tmp, job / LIVENESS_NAME)
    return fd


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
    liveness_fd = _open_liveness(job)
    _write_private(job / "queued-at", repr(time.time()))

    lock_fd = None
    if _queue_off(env):
        print("queue: off", flush=True)
    else:
        lock_fd = _open_lock(env, getuid)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        os.ftruncate(lock_fd, 0)
        os.write(lock_fd, json.dumps({"job": str(job), "pid": os.getpid(), "started": time.time()}).encode())
    try:
        _write_private(job / "started-at", repr(time.time()))
        head, clean = _git_state()
        log_fd = os.open(job / "output.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        timed_out = False
        old_handlers = {s: signal.signal(s, _raise_signalled) for s in CATCH}
        outer_mask = signal.pthread_sigmask(signal.SIG_BLOCK, CATCH)
        try:
            proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log_fd,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=_child_setup(outer_mask),
            )
        except OSError as e:
            signal.pthread_sigmask(signal.SIG_SETMASK, outer_mask)
            os.write(log_fd, f"suite_queue: cannot start command: {e}\n".encode())
            code = 127
        else:
            code = None
            try:
                signal.pthread_sigmask(signal.SIG_SETMASK, outer_mask)
                proc.wait(timeout=max_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_group(proc)
                proc.wait()
            except _Signalled as caught:
                _terminate_group(proc)
                code = 128 + caught.signum
            if code is None:
                code = EXIT_TIMED_OUT if timed_out else _exit_code(proc.returncode)
        finally:
            for s, handler in old_handlers.items():
                signal.signal(s, handler)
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
        _echo_log(job)
        print(_state(job)[0], flush=True)
        return code
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(liveness_fd)


def _echo_log(job: Path) -> None:
    sys.stdout.flush()
    with open(job / "output.log", "rb") as log:
        shutil.copyfileobj(log, sys.stdout.buffer)
    sys.stdout.buffer.flush()


def _run_is_dead(job: Path, getuid) -> bool:
    try:
        fd = os.open(job / LIVENESS_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    except OSError:
        raise Refusal("job-dir-untrusted", f"{job / LIVENESS_NAME} is not a plain file; use a job directory run created.")
    try:
        if os.fstat(fd).st_uid != getuid():
            raise Refusal("job-dir-untrusted", f"{job / LIVENESS_NAME} is not owned by you; use a job directory you own.")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True
    finally:
        os.close(fd)


def _read_float(path: Path) -> float | None:
    try:
        return float(path.read_text())
    except (OSError, ValueError):
        return None


def _minutes_since(path: Path) -> int:
    ts = _read_float(path)
    return 0 if ts is None else max(0, int((time.time() - ts) // 60))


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


def _state(job: Path, getuid=os.getuid) -> tuple[str, int] | None:
    exit_file = job / "exit"
    if exit_file.exists():
        rec = json.loads(exit_file.read_text())
        clean = bool(rec.get("clean")) and bool(rec.get("end_clean")) and rec.get("head") == rec.get("end_head")
        head = rec.get("head") or "none"
        return f"done {rec['code']} head={head} clean={'true' if clean else 'false'}", int(rec["code"])
    if _run_is_dead(job, getuid):
        if exit_file.exists():
            return _state(job, getuid)
        return "lost", EXIT_LOST
    return None


def cmd_wait(argv: list[str], env, getuid) -> int:
    opts, _ = _parse(argv, {"--job", "--timeout"})
    timeout = _positive_number(opts.get("--timeout"), allow_zero=True)
    job = _job_dir(opts)
    if _queue_off(env):
        print("queue: off")
    deadline = time.monotonic() + timeout
    while True:
        state = _state(job, getuid)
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
