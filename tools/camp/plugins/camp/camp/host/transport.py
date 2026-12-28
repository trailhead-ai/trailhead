"""The SSH transport: one camp invocation on one declared host, classified.

Builds a single ``ssh`` argv with ``BatchMode=yes``, ``StrictHostKeyChecking=yes``,
and a ``ConnectTimeout``, assembles the remote command by quoting every element
individually so no far-side shell can interpret any character in it, and
classifies the result into a closed set of outcomes rather than raising a raw
transport error to its caller.

Two bounds. ``connect_timeout`` bounds the handshake, passed straight through
as ssh's own ``ConnectTimeout``. ``execution_timeout`` bounds the whole
invocation on the local side, so a host that connects and then wedges is a
stated outcome (:class:`StoppedResponding`) rather than an indefinite hang.

Classification runs on the exit code and the message together, under a fixed
``LC_ALL=C`` applied to the child's environment regardless of the caller's own
locale, because several outcomes share exit code 255 and the messages that
separate them are locale-dependent.

Resolution order, measured 2026-09-10 against real ``ssh``: a remote camp
invocation exiting 255 is indistinguishable from a transport failure by exit
code alone, and may print nothing. The fixed transport substrings are
therefore matched FIRST — unreachable, then the two host-identity states,
then the authentication-failure signal (:class:`CredentialsRefused`) — and an
otherwise-unmatched 255 is the remote command's own exit, classified as
:class:`RemoteRefusal`. Never the reverse — assuming transport first would
render a genuine remote refusal as a connection failure that never happened.
:class:`CredentialsRefused` covers the single most likely first-contact
failure: ``BatchMode=yes`` with no usable identity loaded produces ``ssh``'s
own ``Permission denied`` line, never a password prompt.

Residual, also measured: terminating the local ``ssh`` child (on the execution
timeout, or on an interrupt unwinding through this call) bounds only the local
side. The remote command is reparented and is not terminated by it — an
interrupted or timed-out invocation may leave a remote camp process running
until it exits on its own. A pty would close that gap by delivering SIGHUP on
channel close, but is not taken here — not, as this module once claimed,
because a pty would mangle the byte-verbatim stream: CRLF translation is not
exclusive to a pty. CPython's own text-mode ``Popen`` (:func:`default_runner`,
via ``encoding="utf-8"``) applies universal-newlines translation on its own,
with no pty and no ssh anywhere — measured 2026-09-11, a bare CR rewritten to
LF locally, before this module ever saw it. :func:`default_runner` is
therefore unusable for a binary-verbatim payload with or without a pty, and it
also passes no ``stdin=PIPE`` at all — the :data:`Runner` signature carries no
input parameter, so it cannot feed a producer regardless of buffering.

Security: the assembled remote command carries slugs, group names, session
references, and the host's camp location. Nothing in this module logs it —
readable by other local users on a multi-user machine.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import threading
from dataclasses import dataclass
from typing import BinaryIO, Callable, Mapping, Sequence

from .config import Host

#: ssh's own handshake bound, seconds. Operator-facing default; override via
#: the ``connect_timeout`` parameter.
DEFAULT_CONNECT_TIMEOUT_SECONDS = 10.0

#: The local-side bound on the whole invocation, seconds — connect plus
#: however long the remote camp takes to answer. Operator-facing default;
#: override via the ``execution_timeout`` parameter.
DEFAULT_EXECUTION_TIMEOUT_SECONDS = 60.0


# Transport-level failure substrings, measured against real ssh on
# 2026-09-10 under LC_ALL=C. All three share exit code 255 with every other
# 255 outcome below, so the message is the only signal.
_DNS_FAILURE = "Could not resolve hostname"
_CONNECTION_REFUSED = "Connection refused"
_CONNECT_TIMEOUT = "Connection timed out"
_NO_ROUTE_TO_HOST = "No route to host"
_NETWORK_UNREACHABLE = "Network is unreachable"
# macOS strerror(ETIMEDOUT) — distinct wording from "Connection timed out"
# above, which is the Linux/glibc form. Both are live: the operator runs two
# Macs, so this is not a hypothetical.
_DARWIN_OPERATION_TIMED_OUT = "Operation timed out"
_UNREACHABLE_SUBSTRINGS = (
    _DNS_FAILURE,
    _CONNECTION_REFUSED,
    _CONNECT_TIMEOUT,
    _NO_ROUTE_TO_HOST,
    _NETWORK_UNREACHABLE,
    _DARWIN_OPERATION_TIMED_OUT,
)

_IDENTITY_CHANGED = "REMOTE HOST IDENTIFICATION HAS CHANGED"

# Never a literal key algorithm name — the message interpolates it
# ("No ED25519 host key is known for ..."), so matching only the
# algorithm-independent halves stays correct for any key type ssh offers.
_IDENTITY_UNKNOWN_A = "host key is known for"
_IDENTITY_UNKNOWN_B = "requested strict checking"

# ssh's own authentication-failure wording, measured 2026-09-10 against real
# ssh under LC_ALL=C with BatchMode=yes and no usable identity loaded:
# "<user>@<host>: Permission denied (publickey)." (and, with more offered
# methods, "Permission denied (publickey,password)."). Never the username or
# the parenthesized method list — both vary by target and by what the local
# ssh-agent offers, so only the invariant "Permission denied" is matched.
_PERMISSION_DENIED = "Permission denied"


@dataclass(frozen=True)
class TransportOutcome:
    """Base of the closed outcome set. Never returned itself."""


@dataclass(frozen=True)
class Answered(TransportOutcome):
    """The remote camp invocation completed. ``exit_code`` is its own, verbatim."""

    stdout: str
    stderr: str
    exit_code: int


@dataclass(frozen=True)
class Unreachable(TransportOutcome):
    """The connection did not complete — DNS failure, refusal, or connect timeout."""

    reason: str


@dataclass(frozen=True)
class StoppedResponding(TransportOutcome):
    """The connection completed and the invocation then exceeded its execution bound."""

    execution_timeout: float


@dataclass(frozen=True)
class IdentityUnknown(TransportOutcome):
    """The host has no pinned key. Routine first contact — camp will not pin one."""


@dataclass(frozen=True)
class IdentityChanged(TransportOutcome):
    """The host presented a key that is not the pinned one."""


@dataclass(frozen=True)
class CampNotResolvable(TransportOutcome):
    """The connection completed but the far side could not run camp."""


@dataclass(frozen=True)
class CredentialsRefused(TransportOutcome):
    """ssh authenticated with nothing — the remote host refused every
    credential offered. The connection never completed and camp never ran;
    the remedy is entirely on the operator's side (load an identity, get it
    authorized on the far side)."""


@dataclass(frozen=True)
class RemoteRefusal(TransportOutcome):
    """The remote camp ran and refused. Its own stderr, carried through unchanged."""

    stdout: str
    stderr: str
    exit_code: int


@dataclass(frozen=True)
class Delivered(TransportOutcome):
    """:func:`fetch_camp_bytes` finished: the remote verb exited 0 and all
    ``bytes_written`` bytes of its stdout are in the caller's handle."""

    bytes_written: int


@dataclass(frozen=True)
class TooLarge(TransportOutcome):
    """:func:`fetch_camp_bytes` killed the child because its stdout exceeded
    ``max_bytes``. The handle holds at most ``max_bytes`` bytes."""

    max_bytes: int


@dataclass(frozen=True)
class RawResult:
    """What a :data:`Runner` hands back from one completed invocation."""

    stdout: str
    stderr: str
    exit_code: int


#: The injected seam, mirroring the ``Tmux`` seam at launch/stop.py:158 — a
#: callable rather than a class, since there is exactly one operation. Raises
#: ``subprocess.TimeoutExpired`` to signal that the invocation exceeded
#: ``execution_timeout`` without answering; any other exception is not part of
#: this seam's contract and propagates to the caller.
Runner = Callable[[Sequence[str], float, Mapping[str, str]], RawResult]


def default_runner(
    argv: Sequence[str], execution_timeout: float, env: Mapping[str, str]
) -> RawResult:
    """Actually run ``argv``, bounded by ``execution_timeout``.

    On timeout, or on any exception unwinding through this call (an interrupt
    included), the child is killed before the exception propagates — the
    local side only; see the module docstring's residual.
    """
    process = subprocess.Popen(
        list(argv),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="surrogateescape",
        env=dict(env),
    )
    try:
        stdout, stderr = process.communicate(timeout=execution_timeout)
    except BaseException:
        # Covers the execution-timeout expiry and every other unwind (an
        # interrupt included) with one handler — the cleanup is the same.
        _kill(process)
        raise
    return RawResult(stdout=stdout, stderr=stderr, exit_code=process.returncode)


def _kill(process: subprocess.Popen) -> None:
    process.kill()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def quote_and_join(camp_bin: str, remote_argv: Sequence[str]) -> str:
    """Quote ``camp_bin`` and every element of ``remote_argv`` individually,
    then join with a single space — the exact remote-command shape ``ssh``
    hands to the far side's login shell to parse and execute as one line.

    Shared by every path that assembles a remote camp invocation (this
    module's own :func:`run_camp`, and the interactive handoff in
    ``host/handoff.py``) so there is exactly one place that decides how a
    remote argv is quoted, never a second implementation of it.
    """
    return " ".join(shlex.quote(part) for part in (camp_bin, *remote_argv))


def _fixed_ssh_options(connect_timeout: float) -> list[str]:
    """The three fixed ``-o`` pairs every remote camp invocation carries —
    shared by every ssh argv this module builds so there is exactly
    one place that decides them, never a second assembly of the same three
    options."""
    return [
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"ConnectTimeout={connect_timeout:g}",
    ]


#: Extra ``-o`` pairs only the raw-bytes fetch carries: it needs no tty, no
#: forwarding of any kind, and no local command, so none is left available.
_FETCH_HARDENING_OPTIONS = (
    "ForwardAgent=no",
    "ForwardX11=no",
    "ClearAllForwardings=yes",
    "PermitLocalCommand=no",
    "RequestTTY=no",
    "Tunnel=no",
)


def _ssh_argv(
    host: Host,
    remote_command: str,
    connect_timeout: float,
    extra_ssh_options: Sequence[str] = (),
    *,
    hardened: bool = False,
) -> list[str]:
    """The full ``ssh`` argv for one remote command — shared by
    :func:`run_camp` and :func:`fetch_camp_bytes`.
    ``remote_command`` is the single string the far side's shell runs; the
    caller assembles it (camp callers with :func:`quote_and_join`). ``hardened``
    adds ``-T``, the no-forwarding options, and ``--`` before the destination."""
    ssh_argv: list[str] = ["ssh"]
    if hardened:
        ssh_argv.append("-T")
    ssh_argv += _fixed_ssh_options(connect_timeout)
    for option in (*(_FETCH_HARDENING_OPTIONS if hardened else ()), *extra_ssh_options):
        ssh_argv += ["-o", option]
    if hardened:
        ssh_argv.append("--")
    ssh_argv += [host.ssh, remote_command]
    return ssh_argv


def run_camp(
    host: Host,
    remote_argv: Sequence[str],
    *,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    execution_timeout: float = DEFAULT_EXECUTION_TIMEOUT_SECONDS,
    runner: Runner = default_runner,
    extra_ssh_options: Sequence[str] = (),
) -> TransportOutcome:
    """Run ``camp <remote_argv...>`` on ``host`` and classify the outcome.

    ``extra_ssh_options`` are additional ``-o key=value`` pairs appended after
    the three fixed ones (``BatchMode``, ``StrictHostKeyChecking``,
    ``ConnectTimeout``) — the seam tests use to point ``UserKnownHostsFile`` at
    a throwaway file; production callers pass none.
    """
    ssh_argv = _ssh_argv(
        host, quote_and_join(host.camp_bin, remote_argv), connect_timeout, extra_ssh_options
    )

    env = {**os.environ, "LC_ALL": "C"}

    try:
        raw = runner(ssh_argv, execution_timeout, env)
    except subprocess.TimeoutExpired:
        return StoppedResponding(execution_timeout=execution_timeout)

    return _classify(raw)


def _classify(raw: RawResult) -> TransportOutcome:
    if raw.exit_code == 0:
        return Answered(stdout=raw.stdout, stderr=raw.stderr, exit_code=raw.exit_code)

    if raw.exit_code == 255:
        for substring in _UNREACHABLE_SUBSTRINGS:
            if substring in raw.stderr:
                return Unreachable(reason=substring)
        if _IDENTITY_CHANGED in raw.stderr:
            return IdentityChanged()
        if _IDENTITY_UNKNOWN_A in raw.stderr and _IDENTITY_UNKNOWN_B in raw.stderr:
            return IdentityUnknown()
        if _PERMISSION_DENIED in raw.stderr:
            return CredentialsRefused()
        return RemoteRefusal(stdout=raw.stdout, stderr=raw.stderr, exit_code=raw.exit_code)

    if raw.exit_code == 127:
        # Unambiguous against every transport failure (all of which are
        # 255), so the message is not required — only the shell's wording
        # for "could not run this" varies (bash: "command not found" for a
        # missing bare command, "No such file or directory" for a wrong
        # camp_bin path; dash/ash: "not found" for both).
        return CampNotResolvable()

    return RemoteRefusal(stdout=raw.stdout, stderr=raw.stderr, exit_code=raw.exit_code)




# -----------------------------------------------------------------------
# fetch_camp_bytes — a remote verb's stdout, verbatim, into a binary handle.
# -----------------------------------------------------------------------

#: The injected seam for :func:`fetch_camp_bytes`: argv and env in, a running
#: binary-mode ``Popen`` with ``stdout`` and ``stderr`` piped out.
FetchSpawner = Callable[[Sequence[str], Mapping[str, str]], "subprocess.Popen[bytes]"]

_FETCH_CHUNK_BYTES = 64 * 1024
_FETCH_STDERR_LIMIT_BYTES = 64 * 1024


def default_fetch_spawner(
    argv: Sequence[str], env: Mapping[str, str]
) -> "subprocess.Popen[bytes]":
    """Spawn ``argv`` in binary mode with no stdin, stdout and stderr piped."""
    return subprocess.Popen(
        list(argv),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(env),
    )


def fetch_camp_bytes(
    host: Host,
    remote_argv: Sequence[str],
    out: "BinaryIO",
    *,
    max_bytes: int,
    execution_timeout: float,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    spawner: FetchSpawner = default_fetch_spawner,
    extra_ssh_options: Sequence[str] = (),
) -> TransportOutcome:
    """Run ``camp <remote_argv...>`` on ``host`` and write its stdout, as raw
    bytes, to ``out`` in chunks — never decoded, never newline-translated,
    never held whole in memory.

    Returns :class:`Delivered` on exit 0; :class:`TooLarge` (child killed, at
    most ``max_bytes`` written) when stdout exceeds the cap;
    :class:`StoppedResponding` (child killed) when ``execution_timeout``
    elapses; otherwise the same classification as :func:`run_camp`, with the
    child's stderr as text (a :class:`RemoteRefusal` carries an empty
    ``stdout`` — the bytes went to ``out``).
    """
    ssh_argv = _ssh_argv(
        host,
        quote_and_join(host.camp_bin, remote_argv),
        connect_timeout,
        extra_ssh_options,
        hardened=True,
    )
    env = {**os.environ, "LC_ALL": "C"}
    process = spawner(ssh_argv, env)

    timed_out = threading.Event()

    def _on_timeout() -> None:
        timed_out.set()
        process.kill()

    stderr_chunks: list[bytes] = []

    def _drain_stderr() -> None:
        kept = 0
        while True:
            chunk = process.stderr.read1(_FETCH_CHUNK_BYTES)
            if not chunk:
                return
            if kept < _FETCH_STDERR_LIMIT_BYTES:
                stderr_chunks.append(chunk[: _FETCH_STDERR_LIMIT_BYTES - kept])
                kept += len(chunk)

    timer = threading.Timer(execution_timeout, _on_timeout)
    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    written = 0
    too_large = False
    try:
        timer.start()
        stderr_thread.start()
        while True:
            chunk = process.stdout.read1(_FETCH_CHUNK_BYTES)
            if not chunk:
                break
            room = max_bytes - written
            if len(chunk) > room:
                out.write(chunk[:room])
                written += room
                too_large = True
                process.kill()
                break
            out.write(chunk)
            written += len(chunk)
        returncode = process.wait()
        stderr_thread.join(timeout=5)
    except BaseException:
        _kill(process)
        raise
    finally:
        timer.cancel()
        if process.poll() is None:
            _kill(process)

    if too_large:
        return TooLarge(max_bytes=max_bytes)
    if returncode == 0:
        return Delivered(bytes_written=written)
    if timed_out.is_set():
        return StoppedResponding(execution_timeout=execution_timeout)
    stderr = b"".join(stderr_chunks).decode("utf-8", errors="surrogateescape")
    return _classify(RawResult(stdout="", stderr=stderr, exit_code=returncode))
