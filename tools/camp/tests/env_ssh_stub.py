"""A stub ``ssh`` that forwards ports, and the rig that installs it, for ``camp env`` attach tests.

Two halves in one stdlib-only file. Imported (``from .env_ssh_stub import AttachRig``) it is the
rig; copied to ``<rig>/bin/ssh`` under a ``#!<interpreter>`` line it is the ``ssh`` the CLI runs.

The stub serves two kinds of call:

* **No ``-N``: an inventory read.** It logs ``{"dest": ...}`` to ``inventory.log`` and prints
  ``<root>/inventory/<destination>`` (exit 255 with ``Could not resolve hostname`` when absent).
* **``-N``: a forward.** It logs the argument list to ``forwards.log``, honours ``-f``, ``-o`` and
  ``-L``, binds every ``-L`` local port and relays each to its ``-L`` target on 127.0.0.1. With
  ``-f`` it forks into the background and the foreground process exits, and the background
  process re-points its descriptors 0, 1 and 2 at /dev/null, exactly as real ``ssh -f`` does
  (measured on OpenSSH 9.6: anything it would say after backgrounding is lost). It re-executes
  itself with argv[0] ``ssh`` (the script path goes through the environment, so the code word holds no
  whitespace) so ``ps`` shows ``ssh -c <code> <args>`` (``-c`` is ssh's own
  cipher option, so the code is the value of an option and the real options follow, as in a real
  forward's ``ssh <args>``).

``<root>/stub.json`` (written by ``AttachRig.configure``) switches in failure modes:

* ``fail_start``: exit 255 before binding anything; a string value is the stderr line.
* ``die_after_fork``: background, then exit at once, leaving no forward.
* ``ignore_term``: ignore SIGTERM in the background process.
* ``bind_first_then_fail``: bind the first ``-L`` port, then exit 255 on the second with ssh's own
  bind-failure lines (``fixtures/env_forward_bind_failure_linux_openssh_9_6.txt``).
* ``parent_hold``: the foreground process lingers after forking until the test calls
  ``AttachRig.release_parent()`` (at most ``HOLD_CAP_SECONDS``), so a test can act while ``ssh -f``
  has not yet returned. ``AttachRig.wait_parent_held()`` returns once it is lingering, and
  ``AttachRig.wait_backgrounded()`` once the forked forward has finished setting itself up (it is
  then signalable and in its own session).

``AttachRig.hold_inventory()`` makes every ``docker`` call and every inventory ``ssh`` wait until
``AttachRig.release_inventory()``, so several attaches can be held after their first look at the process
table and let on to the attach lock together; ``AttachRig.wait_inventory_held(n)`` returns once *n* reads
are waiting.

``AttachRig.hold_ps()`` makes every stub ``ps`` call wait until ``AttachRig.release_ps()`` (at most
``HOLD_CAP_SECONDS``), so the window in which an attach reads the process table, starts its forward or
relay and reads the table again stays open for a second attach to arrive in. It holds the window open
for a relay start as well as a forward start; ``AttachRig.wait_ps_held()`` returns once a ``ps`` call is
waiting.

Using the rig from another test file::

    from .env_ssh_stub import AttachRig

    @pytest.fixture
    def rig(tmp_path):
        r = AttachRig(tmp_path)        # fresh tag namespace, free of any real attachment
        try:
            yield r
        finally:
            r.close()                  # kills every process the namespace owns, closes upstreams

    def test_something(rig):
        env = rig.environment("main")                  # a running env with 3 fake upstreams
        rig.declare_hosts("perseus")                   # hosts.toml, perseus opted in
        rig.host_inventory("perseus", env)             # what `ssh perseus` answers to a read
        done = rig.attach("perseus/levr/main")         # `camp env attach ...`; CompletedProcess
        done = rig.camp("env", "status")               # any camp argv, same environment

``attached_rig(rig)`` makes those three configuring calls for one environment on ``perseus``.
``rig.forwards()`` lists the argument lists of forwards started, ``rig.inventory_reads()`` the
destinations read, ``rig.tagged_pids()`` the live processes carrying this rig's namespace.
"""

from __future__ import annotations

import json
import os
import random
import select
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

MARK = "CAMP_ENV_STUB_REEXEC"
INTERPRETER = "CAMP_ENV_STUB_PYTHON"
SCRIPT = "CAMP_ENV_STUB_SCRIPT"
#: The ``-c`` code word of the re-executed stub: constant and free of whitespace, because ``ps``
#: prints argv space-joined and a space would split the word. The script path travels in SCRIPT.
CODE_WORD = f"__import__('runpy').run_path(__import__('os').environ['{SCRIPT}'],run_name='__main__')"

BIND_FAILURE_TAIL = (
    "channel_setup_fwd_listener_tcpip: cannot listen to port: {port}\nCould not request local forwarding."
)


# --- the stub ssh ------------------------------------------------------------------------------


HOLD_CAP_SECONDS = 60.0


def _root() -> Path:
    return Path(__file__).resolve().parent.parent


def _config() -> dict:
    path = _root() / "stub.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _die(code: int, message: str):
    print(message, file=sys.stderr)
    sys.exit(code)


def _relay(client: socket.socket, target: tuple[str, int]) -> None:
    try:
        upstream = socket.create_connection(target, timeout=5)
    except OSError:
        client.close()
        return

    def pump(source: socket.socket, sink: socket.socket) -> None:
        try:
            while True:
                data = source.recv(65536)
                if not data:
                    break
                sink.sendall(data)
        except OSError:
            pass
        finally:
            try:
                sink.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    back = threading.Thread(target=pump, args=(upstream, client), daemon=True)
    back.start()
    pump(client, upstream)
    back.join()
    client.close()
    upstream.close()


def _destination(args: list[str]) -> str | None:
    if "--" in args and args.index("--") + 1 < len(args):
        return args[args.index("--") + 1]
    return None


def _inventory(args: list[str]) -> None:
    dest = _destination(args)
    with open(_root() / "inventory.log", "a") as log:
        log.write(json.dumps({"dest": dest}) + "\n")
    with open(_root() / "inventory.held", "a") as held:
        held.write("x\n")
    deadline = time.monotonic() + HOLD_CAP_SECONDS
    while (_root() / "inventory.hold").exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    reply = _root() / "inventory" / (dest or "")
    if dest is None or not reply.is_file():
        _die(255, f"ssh: Could not resolve hostname {dest}")
    sys.stdout.write(reply.read_text())
    sys.exit(0)


def _forward(args: list[str]) -> None:
    fork = False
    options: dict[str, str] = {}
    forwards: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "-f":
            fork = True
        elif arg == "-N":
            pass
        elif arg == "-o":
            i += 1
            key, _, value = args[i].partition("=")
            options[key] = value
        elif arg == "-L":
            i += 1
            forwards.append(args[i])
        elif arg == "--":
            break
        i += 1
    with open(_root() / "forwards.log", "a") as log:
        log.write(json.dumps(args) + "\n")

    cfg = _config()
    if cfg.get("fail_start"):
        fail_start = cfg["fail_start"]
        message = fail_start if isinstance(fail_start, str) else "ssh: connect to host: Connection refused"
        _die(255, message)

    listeners: dict[socket.socket, tuple[str, int]] = {}
    for index, spec in enumerate(forwards):
        bind_address, local_port, target_address, target_port = spec.split(":")
        if cfg.get("bind_first_then_fail") and index == 1:
            _die(
                255,
                f"bind [{bind_address}]:{local_port}: Address already in use\n"
                + BIND_FAILURE_TAIL.format(port=local_port),
            )
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((bind_address, int(local_port)))
        except OSError:
            if options.get("ExitOnForwardFailure") == "yes":
                _die(
                    255,
                    f"bind [{bind_address}]:{local_port}: Address already in use\n"
                    + BIND_FAILURE_TAIL.format(port=local_port),
                )
            continue
        sock.listen()
        listeners[sock] = (target_address, int(target_port))

    if fork:
        if os.fork():
            if cfg.get("parent_hold"):
                (_root() / "parent.holding").write_text("")
                deadline = time.monotonic() + HOLD_CAP_SECONDS
                while not (_root() / "parent.release").exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
            os._exit(0)
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
    if cfg.get("ignore_term"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    with open(_root() / "backgrounded.log", "a") as log:
        log.write(f"{os.getpid()}\n")
    if cfg.get("die_after_fork"):
        os._exit(0)

    while True:
        ready, _, _ = select.select(list(listeners), [], [])
        for sock in ready:
            client, _ = sock.accept()
            threading.Thread(target=_relay, args=(client, listeners[sock]), daemon=True).start()


def interpreter_keeping_argv0() -> str:
    """The program to re-execute so that it keeps the argv[0] it is given.

    On a macOS framework Python, `python3` is a launcher that starts the real program under its own
    path, so `ps` would show that path where the stub must show `ssh`; run the real program directly.
    """
    app = Path(sys.base_prefix) / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    return str(app) if sys.platform == "darwin" and app.exists() else sys.executable


def main() -> None:
    args = sys.argv[1:]
    if "-N" not in args:
        _inventory(args)
    if MARK not in os.environ:
        os.environ[MARK] = "1"
        os.environ[INTERPRETER] = sys.executable
        os.environ[SCRIPT] = str(Path(__file__).resolve())
        os.execv(interpreter_keeping_argv0(), ["ssh", "-c", CODE_WORD, *args])
    _forward(args)


# --- the rig -----------------------------------------------------------------------------------

_FIXTURES = Path(__file__).resolve().parent / "fixtures"
_CLI_CAMP = Path(__file__).resolve().parents[1] / "plugins" / "camp" / "cli" / "camp"
_PS_ARGV = ["ps", "-axwwo", "pid=,uid=,command="]

_DOCKER_STUB = """#!/bin/sh
echo x >> "$STUB_DIR/inventory.held"
i=0
while [ -f "$STUB_DIR/inventory.hold" ] && [ "$i" -lt 3000 ]; do sleep 0.02; i=$((i + 1)); done
[ -f "$STUB_DIR/docker.stdout" ] && cat "$STUB_DIR/docker.stdout"
exit 0
"""

_PS_STUB = """#!/bin/sh
n=$(cat "$STUB_DIR/ps.count" 2>/dev/null || echo 0)
n=$((n + 1))
echo "$n" > "$STUB_DIR/ps.count"
if [ -f "$STUB_DIR/ps.hold" ]; then
  : > "$STUB_DIR/ps.held"
  i=0
  while [ -f "$STUB_DIR/ps.hold" ] && [ "$i" -lt 3000 ]; do sleep 0.02; i=$((i + 1)); done
fi
limit=$(cat "$STUB_DIR/ps.limit" 2>/dev/null)
if [ -n "$limit" ] && [ "$n" -gt "$limit" ]; then
  echo "ps: simulated failure" >&2
  exit 1
fi
exec "$REAL_PS" "$@"
"""


_DOCKER_DOWN = """#!/bin/sh
echo "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?" >&2
exit 1
"""


def _ephemeral_low() -> int:
    """First port the kernel hands out for bind-to-0 and outbound connects (IANA's 49152 where unreadable)."""
    try:
        return int(Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return 49152


def quiet_ports(count: int) -> list[int]:
    """*count* distinct bindable loopback ports below the ephemeral range.

    A port drawn by binding port 0 comes from the ephemeral range, so another test worker's listener or
    outbound connection can take it before the code under test binds it. Ports below that range are only
    ever taken by a choice, so a collision needs two workers to draw the same one.
    """
    low, high = 10240, _ephemeral_low() - 1
    chosen: list[int] = []
    while len(chosen) < count:
        port = random.randint(low, high)
        if port not in chosen and port_is_free(port):
            chosen.append(port)
    return chosen


class Upstream:
    """A fake service: answers every connection with its label, then closes."""

    def __init__(self, label: str) -> None:
        self.label = label
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                client, _ = self.sock.accept()
            except OSError:
                return
            try:
                client.sendall(self.label.encode())
            except OSError:
                pass
            client.close()

    def close(self) -> None:
        """Stop listening: shut the socket down first, because a blocked ``accept`` keeps a merely
        closed listening socket open on Linux."""
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


def ask(port: int) -> str:
    """Connect to 127.0.0.1:port and read until the peer closes.

    The upstream answers and closes, the forward relays that close first, so the standard port
    is the side that ends up in TIME_WAIT once this returns.
    """
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        chunks = []
        while True:
            data = sock.recv(1024)
            if not data:
                return b"".join(chunks).decode()
            chunks.append(data)


def port_is_free(port: int) -> bool:
    """True when camp's own port probe finds *port* free (the same rule, not a copy of it)."""
    plugin = str(Path(__file__).resolve().parents[1] / "plugins" / "camp")
    if plugin not in sys.path:
        sys.path.insert(0, plugin)
    from camp.env.attachment import port_holder

    return port_holder(port, lsof_runner=lambda argv: "") is None


@dataclass
class RigEnvironment:
    """One environment as a host's inventory shows it, with fake upstreams behind its ports."""

    group: str
    name: str
    state: str
    ports: list[tuple[int, int]]
    upstreams: list[Upstream] = field(default_factory=list)

    @property
    def standard_ports(self) -> list[int]:
        return [standard for standard, _ in self.ports]

    def record(self) -> str:
        published = ", ".join(f"127.0.0.1:{host}->{standard}/tcp" for standard, host in self.ports)
        docker_state = "running" if self.state == "running" else "exited"
        return f'"{self.group}-env-{self.name}"|"{docker_state}"|"{self.group}"|"{self.name}"|"{published}"\n'


class AttachRig:
    """A hermetic machine for ``camp env attach``: stub ssh/docker/ps, a hosts file, a tag namespace."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "stubs"
        self.bin = self.root / "bin"
        self.bin.mkdir(parents=True)
        (self.root / "inventory").mkdir()
        self.config_dir = tmp_path / "camp-config"
        self.config_dir.mkdir()
        self.state_dir = tmp_path / "camp-state"
        self.ns = "camp-env-t" + uuid.uuid4().hex[:8]
        self._closers: list = []
        self._popens: list[subprocess.Popen] = []
        for tool in ("sh", "cat", "lsof"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        ssh = self.bin / "ssh"
        ssh.write_text(f"#!{sys.executable}\n{Path(__file__).read_text()}")
        ssh.chmod(0o755)
        self._script("ps", _PS_STUB)
        self._script("docker", _DOCKER_STUB)
        self.docker_inventory()

    def _script(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    # -- configuring the machine ---------------------------------------------------------------

    def declare_hosts(
        self, *names: str, opted_in: tuple[str, ...] | None = None, self_name: str | None = None
    ) -> Path:
        """Write hosts.toml declaring each name as ``tduffield@<name>``; *opted_in* defaults to all.

        *self_name* declares this machine's own name, so ``<self_name>/NAME`` targets it.
        """
        opted = names if opted_in is None else opted_in
        text = "env_hosts = [" + ", ".join(f'"{n}"' for n in opted) + "]\n"
        if self_name is not None:
            text += f'self_name = "{self_name}"\n'
        for name in names:
            text += f'\n[hosts.{name}]\nssh = "{self.destination(name)}"\n'
        return self.write_hosts_file(text)

    def write_hosts_file(self, text: str) -> Path:
        path = self.config_dir / "hosts.toml"
        path.write_text(text)
        return path

    @staticmethod
    def destination(host: str) -> str:
        return f"tduffield@{host}"

    def environment(
        self, name: str, *, group: str = "levr", count: int = 3, state: str = "running"
    ) -> RigEnvironment:
        """An environment with *count* ports, each carried to a fake upstream answering ``<name>-<i>``."""
        upstreams = [Upstream(f"{name}-{i}") for i in range(count)] if state == "running" else []
        self._closers += [u.close for u in upstreams]
        standard = sorted(quiet_ports(count)) if state == "running" else []
        ports = list(zip(standard, [u.port for u in upstreams]))
        return RigEnvironment(group, name, state, ports, upstreams)

    @staticmethod
    def inventory_text(*environments: RigEnvironment) -> str:
        header = (_FIXTURES / "env_inventory_header_docker_engine_29_8_0_linux.txt").read_text()
        return header + "".join(e.record() for e in environments)

    def host_inventory(self, host: str, *environments: RigEnvironment) -> None:
        """What ``ssh tduffield@<host>`` answers to an inventory read."""
        (self.root / "inventory" / self.destination(host)).write_text(self.inventory_text(*environments))

    def docker_inventory(self, *environments: RigEnvironment) -> None:
        """What this machine's own ``docker`` answers (nothing by default)."""
        (self.root / "docker.stdout").write_text(self.inventory_text(*environments))

    def docker_down(self) -> None:
        """This machine's own ``docker`` cannot reach its daemon."""
        self._script("docker", _DOCKER_DOWN)

    def configure(self, **switches) -> None:
        (self.root / "stub.json").write_text(json.dumps(switches))

    def hold_ps(self) -> None:
        """Every ``ps`` call waits until ``release_ps``."""
        sleep = self.bin / "sleep"
        if not sleep.exists():
            sleep.symlink_to(shutil.which("sleep"))
        (self.root / "ps.hold").write_text("")

    def hold_inventory(self) -> None:
        """Every ``docker`` call and every inventory ``ssh`` waits until ``release_inventory``."""
        sleep = self.bin / "sleep"
        if not sleep.exists():
            sleep.symlink_to(shutil.which("sleep"))
        (self.root / "inventory.hold").write_text("")

    def release_inventory(self) -> None:
        (self.root / "inventory.hold").unlink(missing_ok=True)

    def wait_inventory_held(self, count: int, timeout: float = 60.0) -> None:
        """Return once *count* inventory reads are waiting on ``hold_inventory``."""
        held = self.root / "inventory.held"
        self._wait(
            lambda: held.exists() and len(held.read_text().split()) >= count,
            timeout,
            f"fewer than {count} inventory reads reached the hold",
        )

    def release_ps(self) -> None:
        (self.root / "ps.hold").unlink(missing_ok=True)

    def wait_ps_held(self, timeout: float = 60.0) -> None:
        """Return once some ``ps`` call is waiting on ``hold_ps``."""
        self._wait(lambda: (self.root / "ps.held").exists(), timeout, "no ps call reached the hold")

    def release_parent(self) -> None:
        (self.root / "parent.release").write_text("")

    def wait_parent_held(self, timeout: float = 60.0) -> None:
        """Return once a foreground ``ssh -f`` is lingering on ``parent_hold``."""
        self._wait(lambda: (self.root / "parent.holding").exists(), timeout, "no ssh -f reached the parent hold")

    def wait_backgrounded(self, timeout: float = 60.0) -> list[int]:
        """Pids of forwards that have forked, left their session and finished setting themselves up."""
        log = self.root / "backgrounded.log"
        self._wait(lambda: log.exists() and log.read_text().strip(), timeout, "no forward finished backgrounding")
        return [int(line) for line in log.read_text().split()]

    @staticmethod
    def _wait(predicate, timeout: float, failure: str) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        raise AssertionError(failure)

    def break_ps_after(self, calls: int) -> None:
        """Every ``ps`` call after the first *calls* fails; 0 fails them all."""
        (self.root / "ps.limit").write_text(str(calls))

    # -- observing -----------------------------------------------------------------------------

    def forwards(self) -> list[list[str]]:
        log = self.root / "forwards.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def inventory_reads(self) -> list[str]:
        log = self.root / "inventory.log"
        return [json.loads(line)["dest"] for line in log.read_text().splitlines()] if log.exists() else []

    def tagged_pids(self) -> list[int]:
        """Live processes of this user whose command line carries this rig's tag namespace."""
        return [pid for pid, command in _process_table() if f"Tag={self.ns}:" in command]

    def wait_tagged(self, timeout: float = 10.0) -> list[int]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            pids = self.tagged_pids()
            if pids:
                return pids
            time.sleep(0.05)
        raise AssertionError("no forward carrying this rig's namespace appeared")

    # -- running -------------------------------------------------------------------------------

    def environ(self) -> dict[str, str]:
        return {
            "PATH": str(self.bin),
            "HOME": str(self.root),
            "CAMP_CONFIG_DIR": str(self.config_dir),
            "CAMP_STATE_DIR": str(self.state_dir),
            "CAMP_ENV_TAG_NAMESPACE": self.ns,
            "STUB_DIR": str(self.root),
            "REAL_PS": shutil.which("ps"),
        }

    def camp(
        self, *args: str, timeout: float = 60.0, cwd: "Path | None" = None, **environ: str
    ) -> subprocess.CompletedProcess:
        """Run ``camp <args>`` in *cwd* (default: the rig's own directory)."""
        return subprocess.run(
            [sys.executable, str(_CLI_CAMP), *args],
            capture_output=True,
            text=True,
            env={**self.environ(), **environ},
            cwd=str(self.root if cwd is None else cwd),
            timeout=timeout,
        )

    def popen_camp(self, *args: str) -> subprocess.Popen:
        proc = subprocess.Popen(
            [sys.executable, str(_CLI_CAMP), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.environ(),
            cwd=str(self.root),
        )
        self._popens.append(proc)
        return proc

    def decoy_forward(
        self, attach_id: str, *, host: str = "perseus", group: str = "levr", name: str = "other"
    ) -> subprocess.Popen:
        """An idle process the process table recognises as a forward carrying *attach_id*.

        It holds no port; it lets a test show that something other than the forward under test
        is left alone. Ended by ``close``.
        """
        standard, published = quiet_ports(2)
        proc = subprocess.Popen(
            [
                "ssh", "-c", "__import__('time').sleep(600)", "-N",
                "-o", f"Tag={self.ns}:{attach_id}:{host}/{group}/{name}",
                "-L", f"127.0.0.1:{standard}:127.0.0.1:{published}",
                "--", self.destination(host),
            ],
            executable=interpreter_keeping_argv0(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._popens.append(proc)
        return proc

    def attach(self, target: str, **environ: str) -> subprocess.CompletedProcess:
        return self.camp("env", "attach", target, **environ)

    def close(self) -> None:
        """End everything this rig's namespace owns and every listener it opened."""
        for proc in self._popens:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()
        for pid in self.tagged_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for close in self._closers:
            close()


def attached_rig(rig: AttachRig, name: str = "main", host: str = "perseus", **kw) -> RigEnvironment:
    """A running environment *name* that *host* (declared and opted in) answers an inventory read with."""
    env = rig.environment(name, **kw)
    rig.declare_hosts(host)
    rig.host_inventory(host, env)
    return env


def local_rig(rig: AttachRig, name: str = "main", **kw) -> RigEnvironment:
    """An environment *name* that this machine's own Docker answers an inventory read with.

    Its published ports are real loopback listeners; its standard ports are drawn by ``quiet_ports``.
    """
    env = rig.environment(name, **kw)
    rig.docker_inventory(env)
    return env


def wait_for(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("condition not reached")


def _process_table() -> list[tuple[int, str]]:
    out = subprocess.run(["ps", "-axwwo", "pid=,uid=,command="], capture_output=True, text=True, check=True).stdout
    rows = []
    for line in out.splitlines():
        pid, uid, command = line.split(None, 2)
        if int(uid) == os.getuid():
            rows.append((int(pid), command))
    return rows


if __name__ == "__main__":
    main()
