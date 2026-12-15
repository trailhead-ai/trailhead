#!/usr/bin/env python3
"""Host-wide queue that bounds how many full test suites run at once.

Parallel workspaces on one host each start a full suite; run together they
starve the machine. Every full-suite command is wrapped in this script so no
more than the host's slot count run at once (one unless configured), and a
caller can wait on the result in slices shorter than the shell tool's ceiling
instead of sleep-polling.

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
                 code, head, clean, end_head, end_clean, timed_out, command
                 (the command's argv, so a reader can tell which command the job ran)
                 (head and clean are the values at start; head is null and
                 clean false outside a git work tree)

run takes a slot, runs the command in its own process group, and exits with
its code. A slot is an exclusive flock on a slot file in the lock dir: slot 0
is suite-queue.lock, slot n is suite-queue.<n>.lock. Waiting runs pass
<lock dir>/suite-queue.gate one at a time, and the one holding the gate polls
the slots and takes the first free one.

Slot count: <lock dir>/suite-queue.json, {"slots": <n>} with n a whole number
from 1 to 64. It lives beside the lock so every session that shares the queue
reads the same count, and it is read on every run and every poll, so a change
reaches runs already waiting. No file means one slot. A file that is not a
regular file owned by you (a symlink included), not JSON, or holds no usable
count also means one slot, and run prints
"queue: ignoring <path>; running one suite at a time" first; it is never a
refusal, because a refused queue is run unwrapped. Past --max-seconds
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

When the command ends in the foreground, run writes the exit record, releases
the alive lock and then the queue lock, restores its signal mask, and only then
prints the suite's own output (the full contents of output.log, which stays on
disk as the record) and the line wait prints for the finished job, formatted
from the record it wrote rather than re-read from disk. It exits with the same
code. A reader that stops draining run's stdout therefore cannot hold the queue.
The git calls that read HEAD and cleanliness time out after 30 seconds; a timed
out call counts as head none and clean false.

Lock dir: $CRAFT_SUITE_QUEUE_DIR, else $XDG_CACHE_HOME/craft, else
~/.cache/craft. Created 0700 only when absent (an existing dir's mode is left
alone); a dir not owned by the current user or writable by its group or by
others, a symlinked lock file, and a lock file that is not a regular file owned
by the current user are refused. A lock that cannot be opened is a refusal,
never an unshared run. The job dir must be owned by the current user; output.log
and the exit record's temporary file are created exclusively and never through a
symlink.

Trust boundary: the queue defends against accidents, other users and link
confusion. Every file it opens in a job dir or the lock dir is opened without
following links and without blocking, and is used only as a regular file owned
by the current user; output.log is echoed only on that condition, and a
malformed or nested exit record or holder is treated as lost or unknown, the
holder capped at 200 characters. A process of the same user that can write the
job dir is outside the model, since it can already rewrite the repo the suite
tests, so forging the job dir's own files is not defended.

Best-effort edges: descendants that leave the process group (below), and a
signal landing in the few bytecodes around the command's spawn and the
exit-record write.

Process groups: the kill on timeout or signal reaches the command's process
group. A descendant that leaves the group (setsid, a daemon, a container
runtime) is outside the guarantee: it can outlive the run and the lock.

wait blocks until <job>/exit is trusted or --timeout seconds pass, then prints:
    done <code> head=<sha> clean=<true|false>   exit <code>
    running for <m>m                            exit 75
    queued behind <job> for <m>m                exit 75
    lost                                        exit 76
clean is true only when the tree was clean at start and at end and HEAD did
not move; a caller accepts a result only when head is the current HEAD and
clean is true. exit is trusted only once the run is dead (nothing holds the
flock on <job>/alive) and only as a regular file owned by you, opened without
following symlinks; while the run lives an exit file is ignored. lost means the
run is dead and exit is missing or malformed (code not an integer, head neither
40 lowercase hex digits nor null). The lock is the evidence, not a pid, because
a pid means nothing across PID namespaces. A job without an alive file has not
started and is never lost. The holder in a queued line is the job that has held
its slot longest, printed with every
character outside A-Za-z0-9._/- replaced by ?.

CRAFT_SUITE_QUEUE=off skips the lock (job files are still written) and run
and wait print "queue: off".

Refusals exit 2 and print to stderr a "reason-code: <code>" line then one
plain sentence. Codes: job-dir-missing, job-dir-used, no-command,
invalid-timeout, lock-dir-unwritable, lock-dir-untrusted, job-dir-untrusted
(the job dir, or its alive, exit or output.log file, is a symlink, is not a
regular file, or is not owned by you).
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import shutil
import stat
import signal
import subprocess
import sys
import time
from pathlib import Path

LOCK_NAME = "suite-queue.lock"
GATE_NAME = "suite-queue.gate"
CONFIG_NAME = "suite-queue.json"
MAX_SLOTS = 64
DEFAULT_MAX_SECONDS = 3600.0
GIT_TIMEOUT_SECONDS = 30.0
HOLDER_MAX_CHARS = 200
POLL_SECONDS = 0.1
EXIT_RUNNING = 75
EXIT_LOST = 76
EXIT_TIMED_OUT = 124
TERM_GRACE_SECONDS = 2.0
CATCH = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
LIVENESS_NAME = "alive"
FULL_HEAD = re.compile(r"[0-9a-f]{40}")
UNSAFE_HOLDER_CHARS = re.compile(r"[^A-Za-z0-9._/-]")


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
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=cwd, timeout=GIT_TIMEOUT_SECONDS
        )
        if head.returncode != 0:
            return None, False
        status = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, cwd=cwd, timeout=GIT_TIMEOUT_SECONDS
        )
        return head.stdout.strip(), status.returncode == 0 and not status.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None, False


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def _create_exclusive(path: Path) -> int:
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)


def _write_exit(job: Path, record: dict) -> None:
    tmp = job / ".exit.tmp"
    try:
        fd = _create_exclusive(tmp)
    except FileExistsError:
        os.unlink(tmp)
        fd = _create_exclusive(tmp)
    with os.fdopen(fd, "w") as f:
        json.dump(record, f)
    os.replace(tmp, job / "exit")


def _slot_name(slot: int) -> str:
    return LOCK_NAME if slot == 0 else f"suite-queue.{slot}.lock"


def _slots(env, getuid) -> tuple[int, str | None]:
    """The host's slot count from <lock dir>/suite-queue.json, and a notice when the file is unusable."""
    path = _lock_dir(env) / CONFIG_NAME
    notice = f"queue: ignoring {path}; running one suite at a time"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return 1, None
    except OSError:
        return 1, notice
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != getuid():
            return 1, notice
        raw = os.read(fd, 4096)
    finally:
        os.close(fd)
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError):
        return 1, notice
    value = doc.get("slots") if isinstance(doc, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_SLOTS:
        return 1, notice
    return value, None


def _open_lock(env, getuid, name: str = LOCK_NAME) -> int:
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
    if stat.S_IMODE(d.stat().st_mode) & (stat.S_IWGRP | stat.S_IWOTH):
        raise Refusal(
            "lock-dir-untrusted",
            f"{d} is writable by others; chmod it to 0700 or point CRAFT_SUITE_QUEUE_DIR elsewhere.",
        )
    try:
        fd = os.open(d / name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise Refusal(
                "lock-dir-untrusted", f"{d / name} is a symlink; remove it so the queue lock is a plain file."
            )
        raise Refusal("lock-dir-unwritable", f"Make {d} a writable directory or point CRAFT_SUITE_QUEUE_DIR elsewhere.")
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != getuid():
        os.close(fd)
        raise Refusal(
            "lock-dir-untrusted",
            f"{d / name} is not a regular file owned by you; remove it so the queue can recreate it.",
        )
    return fd


def _take_slot(env, getuid) -> int:
    """Blocks until a slot is free and returns its locked fd.

    Waiters pass the gate one at a time, so only the first in line polls the
    slots; the slot count is re-read on every pass, so a changed config reaches
    runs that are already waiting.
    """
    gate = _open_lock(env, getuid, GATE_NAME)
    try:
        fcntl.flock(gate, fcntl.LOCK_EX)
        while True:
            slots, _ = _slots(env, getuid)
            for slot in range(slots):
                fd = _open_lock(env, getuid, _slot_name(slot))
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    os.close(fd)
                    continue
                return fd
            time.sleep(POLL_SECONDS)
    finally:
        os.close(gate)


class _Signalled(Exception):
    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


def _raise_signalled(signum, _frame) -> None:
    for s in CATCH:
        signal.signal(s, signal.SIG_IGN)
    raise _Signalled(signum)


def _signal_group(proc: subprocess.Popen, signum: int, killpg=os.killpg) -> None:
    try:
        killpg(proc.pid, signum)
    except ProcessLookupError:
        pass
    except PermissionError:
        # macOS answers EPERM, where Linux answers ESRCH, for a group of ours whose only members are zombies:
        # nothing is left to signal.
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
    if job.stat().st_uid != getuid():
        raise Refusal("job-dir-untrusted", f"{job} is not owned by you; use a job directory you own.")
    if any(job.iterdir()):
        raise Refusal("job-dir-used", "Use a new empty job directory; a reused one could replay an old result.")
    liveness_fd = _open_liveness(job)
    _write_private(job / "queued-at", repr(time.time()))

    lock_fd = None
    if _queue_off(env):
        print("queue: off", flush=True)
    else:
        notice = _slots(env, getuid)[1]
        if notice:
            print(notice, flush=True)
        lock_fd = _take_slot(env, getuid)
        os.ftruncate(lock_fd, 0)
        os.write(lock_fd, json.dumps({"job": str(job), "pid": os.getpid(), "started": time.time()}).encode())
    outer_mask = None
    try:
        _write_private(job / "started-at", repr(time.time()))
        head, clean = _git_state()
        try:
            log_fd = _create_exclusive(job / "output.log")
        except OSError:
            raise Refusal("job-dir-untrusted", f"{job / 'output.log'} already exists; use an empty job directory.")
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
            code, timed_out = _supervise(proc, max_seconds, outer_mask)
        finally:
            for s, handler in old_handlers.items():
                signal.signal(s, handler)
            os.close(log_fd)
        end_head, end_clean = _git_state()
        record = {
            "code": code,
            "head": head,
            "clean": clean,
            "end_head": end_head,
            "end_clean": end_clean,
            "timed_out": timed_out,
            "command": command,
        }
        _write_exit(job, record)
        done_line = _done_line(record)[0]
        os.close(liveness_fd)
        liveness_fd = None
        if lock_fd is not None:
            os.close(lock_fd)
            lock_fd = None
        signal.pthread_sigmask(signal.SIG_SETMASK, outer_mask)
        outer_mask = None
        _echo_log(job, getuid)
        print(done_line, flush=True)
        return code
    finally:
        if outer_mask is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, outer_mask)
        if lock_fd is not None:
            os.close(lock_fd)
        if liveness_fd is not None:
            os.close(liveness_fd)


def _supervise(proc: subprocess.Popen, max_seconds: float, outer_mask: set[int]) -> tuple[int, bool]:
    signum = None
    timed_out = False
    try:
        try:
            signal.pthread_sigmask(signal.SIG_SETMASK, outer_mask)
            proc.wait(timeout=max_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_group(proc)
            proc.wait()
        code = EXIT_TIMED_OUT if timed_out else _exit_code(proc.returncode)
    except _Signalled as caught:
        signum = caught.signum
        timed_out = False
        code = 128 + signum
    finally:
        signal.pthread_sigmask(signal.SIG_BLOCK, CATCH)
        if signum is not None:
            _terminate_group(proc)
    return code, timed_out


def _open_plain_file(path: Path, getuid) -> int | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != getuid():
        os.close(fd)
        return None
    return fd


def _echo_log(job: Path, getuid) -> None:
    sys.stdout.flush()
    fd = _open_plain_file(job / "output.log", getuid)
    if fd is None:
        return
    with os.fdopen(fd, "rb") as log:
        shutil.copyfileobj(log, sys.stdout.buffer)
    sys.stdout.buffer.flush()


def _run_is_dead(job: Path, getuid) -> bool:
    try:
        fd = os.open(job / LIVENESS_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    except OSError:
        raise Refusal(
            "job-dir-untrusted", f"{job / LIVENESS_NAME} is not a plain file; use a job directory run created."
        )
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != getuid():
            raise Refusal(
                "job-dir-untrusted",
                f"{job / LIVENESS_NAME} is not a regular file owned by you; use a job directory you own.",
            )
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True
    finally:
        os.close(fd)


def _exit_record(raw: bytes) -> dict | None:
    try:
        rec = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(rec, dict):
        return None
    code, head = rec.get("code"), rec.get("head")
    if isinstance(code, bool) or not isinstance(code, int):
        return None
    if head is not None and not (isinstance(head, str) and FULL_HEAD.fullmatch(head)):
        return None
    return rec


def _done_line(rec: dict) -> tuple[str, int]:
    clean = bool(rec.get("clean")) and bool(rec.get("end_clean")) and rec.get("head") == rec.get("end_head")
    head = rec.get("head") or "none"
    return f"done {rec['code']} head={head} clean={'true' if clean else 'false'}", rec["code"]


def _read_exit_bytes(job: Path, getuid) -> bytes | None:
    path = job / "exit"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError:
        raise Refusal("job-dir-untrusted", f"{path} is not a plain file; use a job directory run created.")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != getuid():
            raise Refusal(
                "job-dir-untrusted", f"{path} is not a regular file owned by you; use a job directory you own."
            )
        return os.read(fd, 65536)
    finally:
        os.close(fd)


def _read_exit(job: Path, getuid) -> tuple[str, int] | None:
    raw = _read_exit_bytes(job, getuid)
    if raw is None:
        return None
    rec = _exit_record(raw)
    if rec is None:
        return "lost", EXIT_LOST
    return _done_line(rec)


def _read_float(path: Path) -> float | None:
    try:
        return float(path.read_text())
    except (OSError, ValueError):
        return None


def _minutes_since(path: Path) -> int:
    ts = _read_float(path)
    return 0 if ts is None else max(0, int((time.time() - ts) // 60))


def _slot_holder(path: Path, getuid) -> tuple[float, str] | None:
    """When the slot is held: when its holder started and its printable job, "unknown" when unreadable."""
    fd = _open_plain_file(path, getuid)
    if fd is None:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            pass
        else:
            return None
        try:
            record = json.loads(os.pread(fd, 65536, 0) or b"{}")
            holder = record.get("job", "unknown")
            started = record.get("started")
        except (ValueError, AttributeError, RecursionError):
            return float("inf"), "unknown"
        when = float(started) if isinstance(started, (int, float)) and not isinstance(started, bool) else float("inf")
        return when, UNSAFE_HOLDER_CHARS.sub("?", str(holder))[:HOLDER_MAX_CHARS]
    finally:
        os.close(fd)


def _holder(env, getuid) -> str:
    """The job that has held its slot longest, the one a queued job most likely follows."""
    slots, _ = _slots(env, getuid)
    held = [h for h in (_slot_holder(_lock_dir(env) / _slot_name(s), getuid) for s in range(slots)) if h]
    return min(held)[1] if held else "unknown"


def trusted_record(job: Path, getuid=os.getuid) -> dict | None:
    """The exit record of a finished run, read as wait reads it (the run is dead, the file a regular file you own),
    or None when the run has not ended or the record is missing or malformed. A caller uses it for what the done line
    does not carry, such as the command that ran."""
    if not _run_is_dead(job, getuid):
        return None
    raw = _read_exit_bytes(job, getuid)
    return None if raw is None else _exit_record(raw)


def _state(job: Path, getuid=os.getuid) -> tuple[str, int] | None:
    if _run_is_dead(job, getuid):
        return _read_exit(job, getuid) or ("lost", EXIT_LOST)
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
        print(f"queued behind {_holder(env, getuid)} for {_minutes_since(job / 'queued-at')}m")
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
