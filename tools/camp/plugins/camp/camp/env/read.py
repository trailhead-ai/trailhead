"""Read one machine's environments: locally through Docker, or over ssh through the transport.

``read_local`` and ``read_remote`` each return a :class:`MachineInventory` and never raise
for anything the machine or the network does. ``kind`` is one of

* ``ENVIRONMENTS`` — the reply started with the inventory header and every record parsed;
  ``environments`` holds them (possibly none: an empty machine, not a failure);
* ``DOCKER_NOT_INSTALLED`` — no ``docker`` to run;
* ``DOCKER_NOT_RUNNING`` — ``docker`` could not reach its daemon;
* ``UNREADABLE`` — no believable answer; ``reason`` is one printable line saying why.

``environments`` is empty unless ``kind`` is ``ENVIRONMENTS``; ``reason`` is empty unless it is
``UNREADABLE``.

How a reply is classified
-------------------------
Success is never read from an exit status: an ssh server on a Mac may report 0 whatever the remote
command did. Failure is read from one status only: ssh's own exit 255 (a connection that failed or
dropped mid-reply) is never believed, even when stdout carries the header and records; the reason
is stderr's first line, else ``ssh exited 255 without a reason``. Any other status leaves the reply
to be judged by its content: it is believed when its stdout starts with the inventory header
(``camp.env.contract.parse_inventory`` then decides every record or the whole reply is
unreadable). When stdout lacks the header, stderr names what happened, matched case-insensitively:

* Docker not installed — stderr carries a shell's missing-command wording that names ``docker``:
  ``docker: not found`` / ``docker: command not found`` (sh, dash, bash), ``command not found:
  docker`` (zsh) or ``Unknown command: docker`` (fish); also a local ``FileNotFoundError`` and, over
  ssh, the transport's exit 127. A ``not found`` that does not name ``docker`` (a missing Docker
  context, say) is unreadable with that line as the reason.
* Docker not running — stderr contains ``Cannot connect to the Docker daemon`` or
  ``failed to connect to the docker API`` (a missing socket file prints the second).
* Exit 0 with nothing on stdout or stderr — unreadable, ``empty reply``.
* Anything else — unreadable, carrying stderr's first non-blank line, or the parser's reason when
  stderr says nothing.

The daemon phrases are checked before the not-found ones.

The bound
---------
``READ_TIMEOUT_SECONDS`` bounds a whole read — connection and Docker's answer together. It is read
when a read starts, so changing it takes effect on the next call. A read that exceeds it is
unreadable, ``no answer within <N>s``. A remote reply is read to at most ``MAX_REPLY_BYTES``; a
larger one is unreadable, ``reply too large``.

Transport failures
------------------
Each class maps to its own reason, in the operator's words and with the next step where there is
one: unreachable names the transport's own cause; an unpinned host key says to run ``ssh
<destination> once to pin it``; a changed host key says to check it; refused credentials say so; a
host that stopped responding is the timeout reason. Every reason from far-side text passes through
``camp.printable.printable_line``: one line, printable characters only, at most 200 characters.

Reading several machines
------------------------
``read_concurrently`` starts every read in a sequence at once, each on its own daemon thread (no
pool, so nothing waits out a read's bound at shutdown or interpreter exit), and yields
``(key, MachineInventory)`` in input order: each result as soon as it and every read before it have
finished. A read that raises is that slot's ``UNREADABLE`` with reason ``read failed (<exception
type name>)``; the message is never carried. No slot is dropped or reordered.

Interrupting a read
-------------------
A signal reaches only the main thread, so reads on worker threads cannot see it. Reads given a
:class:`ProcessSet`'s ``runner`` register every local ssh or docker child they start there, and
``read_concurrently``'s return value, used as a context manager, ends all of them when the caller
stops consuming: a ``KeyboardInterrupt``, a closed stdout, any exception. A child that starts after
that point is ended as it starts. This holds whether the signal also reached the children (a
terminal's Ctrl-C) or only camp's own process, and nothing is left running or holding camp open.
Only the direct ssh or docker child is ended, not anything it started in turn.

``runner`` is injected for tests. Left unset, the reads run the real ``docker`` (locally) or ``ssh``
(remotely), each found through ``PATH`` when the call is made.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Literal, TypeVar

from ..host import transport
from ..host.config import Host
from ..printable import printable_line
from .contract import (
    INVENTORY_ARGV,
    INVENTORY_REMOTE_COMMAND,
    Environment,
    Unreadable,
    has_inventory_header,
    parse_inventory,
)

_Key = TypeVar("_Key")

ENVIRONMENTS = "environments"
DOCKER_NOT_INSTALLED = "docker-not-installed"
DOCKER_NOT_RUNNING = "docker-not-running"
UNREADABLE = "unreadable"

#: How long one machine's read may take, connection included, seconds.
READ_TIMEOUT_SECONDS = 30

#: The most stdout a read takes from a machine, bytes.
MAX_REPLY_BYTES = 1024 * 1024

_LINE_BREAK = re.compile(r"[\r\n]+")
# Each shell words a missing command differently; all name the command. The fish form is a prefix
# match because its capture ran a stand-in named ``dockerk2probe``.
_NOT_INSTALLED = re.compile(
    r"docker: (?:command )?not found|command not found: docker|unknown command: docker",
    re.IGNORECASE,
)
_NOT_RUNNING_PHRASES = ("cannot connect to the docker daemon", "failed to connect to the docker api")


@dataclass(frozen=True)
class MachineInventory:
    kind: Literal["environments", "docker-not-installed", "docker-not-running", "unreadable"]
    environments: tuple[Environment, ...] = ()
    reason: str = ""


def _unreadable(reason: str) -> MachineInventory:
    return MachineInventory(UNREADABLE, reason=printable_line(reason).strip())


def _timeout() -> MachineInventory:
    return _unreadable(f"no answer within {READ_TIMEOUT_SECONDS:g}s")


def _first_line(text: str) -> str:
    for line in _LINE_BREAK.split(text):
        if printable_line(line).strip():
            return line
    return ""


def _parsed(stdout: str) -> MachineInventory:
    try:
        return MachineInventory(ENVIRONMENTS, tuple(parse_inventory(stdout)))
    except Unreadable as error:
        return _unreadable(str(error))


def _from_reply(stdout: str, stderr: str, exit_code: int) -> MachineInventory:
    if has_inventory_header(stdout):
        return _parsed(stdout)
    lowered = stderr.lower()
    if any(phrase in lowered for phrase in _NOT_RUNNING_PHRASES):
        return MachineInventory(DOCKER_NOT_RUNNING)
    if _NOT_INSTALLED.search(stderr):
        return MachineInventory(DOCKER_NOT_INSTALLED)
    line = _first_line(stderr)
    if line:
        return _unreadable(line)
    if not stdout.strip():
        if exit_code == 0:
            return _unreadable("empty reply")
        return _unreadable(f"docker exited {exit_code} without a reason")
    # No header here, so the parser refuses the reply and its reason names that.
    return _parsed(stdout)


def read_local(*, runner: transport.BoundedRunner = transport.bounded_runner) -> MachineInventory:
    """Read this machine's environments by running Docker here."""
    env = {**os.environ, "LC_ALL": "C"}
    try:
        result = runner(list(INVENTORY_ARGV), READ_TIMEOUT_SECONDS, env, MAX_REPLY_BYTES)
    except FileNotFoundError:
        return MachineInventory(DOCKER_NOT_INSTALLED)
    except subprocess.TimeoutExpired:
        return _timeout()
    except OSError as error:
        return _unreadable(f"cannot run docker: {error.strerror or error}")
    if len(result.stdout.encode("utf-8", errors="surrogateescape")) > MAX_REPLY_BYTES:
        return _unreadable("reply too large")
    return _from_reply(result.stdout, result.stderr, result.exit_code)


def read_remote(
    name: str,
    host: Host,
    *,
    connect_timeout: float,
    runner: transport.BoundedRunner = transport.bounded_runner,
) -> MachineInventory:
    """Read host ``name``'s environments over ssh. ``connect_timeout`` is ssh's handshake bound.

    Never raises: an ssh that cannot start (missing, not executable) is unreadable, caught here
    as ``read_local`` catches a docker that cannot run, so ``run_remote_command`` keeps its
    contract for its other callers.
    """
    try:
        outcome = transport.run_remote_command(
            host,
            INVENTORY_REMOTE_COMMAND,
            connect_timeout=connect_timeout,
            execution_timeout=READ_TIMEOUT_SECONDS,
            max_stdout_bytes=MAX_REPLY_BYTES,
            runner=runner,
        )
    except OSError as error:
        return _unreadable(f"cannot run ssh: {error.strerror or error}")
    destination = host.ssh
    if isinstance(outcome, (transport.Answered, transport.RemoteRefusal)):
        if outcome.exit_code == 255:
            return _unreadable(_first_line(outcome.stderr) or "ssh exited 255 without a reason")
        return _from_reply(outcome.stdout, outcome.stderr, outcome.exit_code)
    if isinstance(outcome, transport.CampNotResolvable):
        return MachineInventory(DOCKER_NOT_INSTALLED)
    if isinstance(outcome, transport.Unreachable):
        return _unreadable(f"unreachable ({outcome.reason})")
    if isinstance(outcome, transport.IdentityUnknown):
        return _unreadable(f"the host key is not pinned; run ssh {destination} once to pin it")
    if isinstance(outcome, transport.IdentityChanged):
        return _unreadable(
            f"the host key for {destination} has changed; check it before connecting again"
        )
    if isinstance(outcome, transport.CredentialsRefused):
        return _unreadable("ssh credentials were refused")
    if isinstance(outcome, transport.StoppedResponding):
        return _timeout()
    if isinstance(outcome, transport.TooLarge):
        return _unreadable("reply too large")
    return _unreadable(transport.outcome_detail(outcome))


_REAP_SECONDS = 2.0


class ProcessSet:
    """The local processes a set of reads started, so they can be ended together.

    ``runner`` is a ``transport.BoundedRunner`` that records each child it starts; hand it to
    ``read_local`` / ``read_remote`` as their ``runner``. ``kill`` ends every recorded child that is
    still running, then waits (bounded, ``_REAP_SECONDS`` in all) until each has been reaped and
    every read that was between starting a child and recording it has recorded it and ended it, so
    a read that had not yet recorded its child when ``kill`` ran never leaves a process behind.
    """

    def __init__(self) -> None:
        self._lock = threading.Condition()
        self._started: list[subprocess.Popen] = []
        self._running = 0
        self._killed = False

    def runner(self, argv, execution_timeout, env, max_stdout_bytes) -> transport.RawResult:
        with self._lock:
            self._running += 1
        try:
            return transport.bounded_runner(
                argv, execution_timeout, env, max_stdout_bytes, on_start=self._add
            )
        finally:
            with self._lock:
                self._running -= 1
                self._lock.notify_all()

    def _add(self, process: subprocess.Popen) -> None:
        with self._lock:
            if self._killed:
                process.kill()
            else:
                self._started.append(process)

    def kill(self) -> None:
        deadline = time.monotonic() + _REAP_SECONDS
        with self._lock:
            self._killed = True
            for process in self._started:
                if process.poll() is None:
                    process.kill()
            # A read between Popen and recording its child kills it on recording; wait for it.
            self._lock.wait_for(lambda: self._running == 0, timeout=max(0.0, deadline - time.monotonic()))
        for process in self._started:
            try:
                process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass


class ConcurrentReads:
    """What ``read_concurrently`` returns: iterate it for ``(key, inventory)`` pairs in input order.

    ``close`` (or leaving a ``with`` block, however it is left) ends every process the reads started
    through the :class:`ProcessSet`, whether or not iteration ever began.
    """

    def __init__(
        self, results: Iterator[tuple[_Key, MachineInventory]], processes: ProcessSet | None
    ) -> None:
        self._results = results
        self._processes = processes

    def __iter__(self) -> Iterator[tuple[_Key, MachineInventory]]:
        return self._results

    def close(self) -> None:
        if self._processes is not None:
            self._processes.kill()

    def __enter__(self) -> "ConcurrentReads":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


def read_concurrently(
    reads: Sequence[tuple[_Key, Callable[[], MachineInventory]]],
    processes: ProcessSet | None = None,
) -> ConcurrentReads:
    """Start every read now, one daemon thread each; yield ``(key, inventory)`` in input order.

    Each result is yielded as soon as it and every earlier read have finished. A read that raises
    becomes that slot's unreadable ``read failed (<exception type name>)``.

    Pass the :class:`ProcessSet` whose ``runner`` the reads use, and use the return value as a
    context manager: when the caller stops consuming for any reason (an interrupt, a closed stdout,
    any exception) the ``with`` block ends every child the reads started before control moves on.
    """
    slots: list[tuple[_Key, threading.Event, list[MachineInventory]]] = []
    for key, run in reads:
        done = threading.Event()
        box: list[MachineInventory] = []

        def work(run=run, done=done, box=box) -> None:
            try:
                box.append(run())
            except BaseException as error:
                box.append(_unreadable(f"read failed ({type(error).__name__})"))
            finally:
                done.set()

        slots.append((key, done, box))
        threading.Thread(target=work, daemon=True).start()

    def results() -> Iterator[tuple[_Key, MachineInventory]]:
        for key, done, box in slots:
            done.wait()
            yield key, box[0]

    return ConcurrentReads(results(), processes)



