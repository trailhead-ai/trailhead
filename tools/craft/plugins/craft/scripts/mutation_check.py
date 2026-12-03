#!/usr/bin/env python3
"""Mutation-check helper for the executor's Mechanisms.

Applies each mutation of a spec to one file, runs the tests, and puts the file back
from a scratch copy it made first. One call replaces a hand-written check-and-restore
loop. Stdlib only; restores from its own scratch copy and never from git.

Usage:
    mutation_check.py <spec.json | -> [--assertion-pattern REGEX]

The spec is a JSON object, read from the path given or, for `-`, from stdin:
    {"file": "pkg/mod.py",
     "test_command": ["python3", "-m", "pytest", "-q", "tests/test_mod.py"],
     "timeout": 120,
     "mutations": [{"id": "M1", "kind": "revert", "old": "a + b", "new": "a - b",
                    "expected_test": "tests/test_mod.py::test_adds"}]}
`test_command` is an argv list, or a string split like a shell would. It runs from the
current directory; `file` is resolved from there. `timeout` is seconds per test run.

Order of work:
  1. The test command runs once on the unmutated file. If it does not pass, nothing
     is mutated (exit 2): a test that was already failing makes every mutation look red.
  2. Per mutation: the file is copied into a scratch directory made under $TMPDIR; the
     edit is applied only when `old` occurs exactly once; the tests run under the
     timeout; the file is restored from the scratch copy in a `finally` and the restored
     bytes are checked against the copy's sha256. Before restoring, if the file is no
     longer the bytes the helper wrote, the restore is refused and the scratch directory
     is kept so the baseline can be recovered by hand.

stdout carries one transcript entry per mutation in the executor's commit-body mutation
format: test id, kind and exact edit, the failing assertion lines (those matching
--assertion-pattern, else the tail of the test output), and the restore with its hash
check. stderr carries diagnostics and the scratch lifecycle.

Exit codes:
    0  every mutation went red and the file was restored
    1  a mutation stayed green (a finding; the file is still restored)
    2  fail-closed: bad spec or --assertion-pattern, a symlinked file, an unexpected error,
        SIGTERM/SIGHUP/SIGINT (the file is restored first), failing clean run, `old` matching 0 or 2+ times, a test
       command that crashed or timed out, a restore that failed its hash check, or a
       file changed underneath the helper while the tests ran
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

TAIL_LINES = 12
KILL_WAIT = 5
_SIGNALS = {signal.SIGTERM, signal.SIGHUP, signal.SIGINT}
_fired = False


class Refusal(Exception):
    """A fail-closed condition: reported on stderr, exit 2."""


class Terminated(Refusal):
    """SIGTERM, SIGHUP or SIGINT arrived; raised so the restore in each `finally` runs."""


def _on_signal(signum: int, _frame) -> None:
    """Only the first delivery raises: a later one would otherwise raise inside a `finally`
    and skip the restore or the process-group kill that the first one is running."""
    global _fired
    if _fired:
        return
    _fired = True
    raise Terminated(f"terminated by {signal.Signals(signum).name}")


def _err(msg: str) -> None:
    print(f"mutation-check: {msg}", file=sys.stderr)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_spec(source: str) -> dict:
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text()
        spec = json.loads(text)
    except (OSError, ValueError) as e:
        raise Refusal(f"cannot read spec {source!r}: {e}")
    if not isinstance(spec, dict):
        raise Refusal("spec must be a JSON object")
    for key in ("file", "test_command", "timeout", "mutations"):
        if key not in spec:
            raise Refusal(f"spec lacks {key!r}")
    cmd = spec["test_command"]
    if isinstance(cmd, str):
        cmd = shlex.split(cmd)
    if not isinstance(cmd, list) or not cmd or not all(isinstance(a, str) for a in cmd):
        raise Refusal("test_command must be a non-empty argv list or string")
    spec["test_command"] = cmd
    if not isinstance(spec["file"], str) or not spec["file"]:
        raise Refusal("file must be a non-empty string path")
    timeout = spec["timeout"]
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise Refusal("timeout must be a finite positive number of seconds")
    muts = spec["mutations"]
    if not isinstance(muts, list) or not muts:
        raise Refusal("mutations must be a non-empty list")
    for m in muts:
        if not isinstance(m, dict) or not all(
            isinstance(m.get(k), str) for k in ("id", "kind", "old", "new", "expected_test")
        ):
            raise Refusal("each mutation needs string id, kind, old, new and expected_test")
        if not m["old"]:
            raise Refusal(f"mutation {m['id']}: old must not be empty")
    return spec


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill the test command's whole process group and reap it, without waiting on a
    grandchild that still holds the output pipe."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.wait(timeout=KILL_WAIT)
    except subprocess.TimeoutExpired:
        pass
    if proc.stdout:
        proc.stdout.close()


def _run_tests(cmd: list[str], timeout: float) -> tuple[int, str]:
    """Run the test command; return (returncode, combined output). Raises Refusal on a
    command that cannot start, is killed by a signal, or exceeds the timeout.

    Termination signals are blocked except while waiting on the test command, so an
    interruption can only surface where the `finally` below is about to run; the caller's
    mask is put back last."""
    caller_mask = signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
    try:
        return _spawn_and_wait(cmd, timeout)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, caller_mask)


def _spawn_and_wait(cmd: list[str], timeout: float) -> tuple[int, str]:
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
            preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, ()),
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
    except OSError as e:
        raise Refusal(f"test command crashed before running: {e}")
    try:
        try:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGNALS)
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Refusal(f"test command timed out after {timeout:g}s")
    finally:
        signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
        _kill_group(proc)
    if proc.returncode < 0:
        raise Refusal(f"test command crashed (killed by signal {-proc.returncode})")
    return proc.returncode, out


def _failing_lines(output: str, pattern: str | None) -> tuple[str, list[str]]:
    """Return (label, lines): the lines matching the pattern, else the output tail."""
    lines = output.splitlines()
    if pattern:
        hits = [ln for ln in lines if re.search(pattern, ln)]
        if hits:
            return "failing assertion", hits
        return "output tail (no line matched --assertion-pattern)", lines[-TAIL_LINES:]
    return "output tail", lines[-TAIL_LINES:]


def _restore(target: Path, copy: Path, mutated: bytes, wrote: bool, baseline_sha: str, stat, mid: str) -> None:
    """Put the baseline back. A write that never completed is undone unconditionally;
    otherwise the file must still hold the bytes the helper wrote."""
    try:
        current = target.read_bytes()
    except OSError as e:
        raise Refusal(f"mutation {mid}: cannot read {target} after the tests ran ({e}); restore refused")
    if wrote and current != mutated:
        raise Refusal(f"mutation {mid}: {target} changed while the tests ran; restore refused")
    try:
        target.write_bytes(copy.read_bytes())
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        restored = target.read_bytes()
    except OSError as e:
        raise Refusal(f"mutation {mid}: restore failed ({e})")
    if _sha(restored) != baseline_sha:
        raise Refusal(f"mutation {mid}: restored bytes do not match the baseline")


def _check_one(target: Path, m: dict, cmd: list[str], timeout: float, pattern: str | None) -> tuple[bool, str]:
    """Run one mutation; return (red, transcript entry). Termination signals stay blocked
    from before the scratch copy is made until the file is restored; they can only arrive
    while the test command is awaited (see _run_tests)."""
    caller_mask = signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
    try:
        return _check_one_masked(target, m, cmd, timeout, pattern)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, caller_mask)


def _check_one_masked(target: Path, m: dict, cmd: list[str], timeout: float, pattern: str | None) -> tuple[bool, str]:
    baseline = target.read_bytes()
    baseline_stat = target.stat()
    baseline_sha = _sha(baseline)
    count = baseline.count(m["old"].encode())
    if count != 1:
        raise Refusal(f"mutation {m['id']}: old string matches {count} times, need exactly 1; nothing written")
    mutated = baseline.replace(m["old"].encode(), m["new"].encode(), 1)

    scratch = Path(tempfile.mkdtemp(prefix="mutcheck.", dir=os.environ.get("TMPDIR") or None))
    copy = scratch / (target.name + ".baseline")
    at_risk = False
    try:
        copy.write_bytes(baseline)
        _err(f"scratch {scratch}")
        wrote = False
        at_risk = True
        try:
            target.write_bytes(mutated)
            wrote = True
            # Same-size edits within one second would otherwise reuse a cached bytecode file:
            # the child never writes bytecode, and the mutated file gets a distinct mtime so a
            # bytecode file from an earlier run is not reused either.
            os.utime(target, ns=(baseline_stat.st_atime_ns, baseline_stat.st_mtime_ns + 2_000_000_000))
            rc, out = _run_tests(cmd, timeout)
        finally:
            _restore(target, copy, mutated, wrote, baseline_sha, baseline_stat, m["id"])
            at_risk = False
    finally:
        if at_risk:
            _err(
                f"baseline kept at {copy} ; restore by hand: "
                f"cp {shlex.quote(str(copy))} {shlex.quote(str(target.absolute()))}"
            )
        else:
            try:
                shutil.rmtree(scratch)
                _err(f"scratch removed {scratch}")
            except OSError as e:
                _err(f"could not remove scratch {scratch}: {e}")

    red = rc != 0
    header = f"{m['id']} [{m['kind']}] expected test: {m['expected_test']}"
    if red:
        seen = m["expected_test"].split("::")[-1] in out
        header += f" (seen in failing output: {'yes' if seen else 'no'})"
    entry = [header, f"  edit: {m['old']!r} -> {m['new']!r}"]
    if red:
        label, lines = _failing_lines(out, pattern)
        entry.append(f"  result: RED (exit {rc}); {label}:")
        entry += [f"    {ln}" for ln in lines]
    else:
        entry.append("  result: GREEN (tests passed); FINDING: the mutation was not caught")
    entry.append(f"  restore: from scratch copy; sha256 {baseline_sha[:16]} matches baseline")
    return red, "\n".join(entry)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Run a mutation check and restore the file.")
    ap.add_argument("spec", help="path to the spec JSON, or - for stdin")
    ap.add_argument("--assertion-pattern", help="regex picking the failing-assertion lines out of the test output")
    args = ap.parse_args(argv)
    for sig in _SIGNALS:
        signal.signal(sig, _on_signal)
    try:
        spec = _load_spec(args.spec)
        if args.assertion_pattern:
            try:
                re.compile(args.assertion_pattern)
            except re.error as e:
                raise Refusal(f"--assertion-pattern is not a valid regex: {e}")
        target = Path(spec["file"])
        if target.is_symlink():
            raise Refusal(f"file {spec['file']!r} is a symlink; refusing to write through it")
        if not target.is_file():
            raise Refusal(f"file {spec['file']!r} not found")
        cmd, timeout = spec["test_command"], float(spec["timeout"])
        rc, out = _run_tests(cmd, timeout)
        if rc != 0:
            failing = "\n".join(_failing_lines(out, None)[1])
            raise Refusal("clean baseline test run failed; nothing mutated:\n" + failing)
        greens = 0
        for m in spec["mutations"]:
            red, entry = _check_one(target, m, cmd, timeout, args.assertion_pattern)
            print(entry, flush=True)
            greens += not red
        total = len(spec["mutations"])
        print(f"summary: {total - greens} of {total} mutations red, file restored after each")
        return 1 if greens else 0
    except Refusal as e:
        _err(str(e))
        return 2
    except Exception as e:
        _err(f"unexpected {type(e).__name__}: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
