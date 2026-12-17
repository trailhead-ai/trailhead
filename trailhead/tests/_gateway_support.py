"""Shared fixtures for tests that reach Outpost over its gateway socket.

``StubOutpost`` stands in for Outpost on the unix socket it serves (``<state>/gateway/gateway.sock``): it records
every request and answers each with one reply.
"""

from __future__ import annotations

import json
import os
import socket
import socketserver
import sys
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    """A loopback port nothing is listening on (once this returns)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def gateway_socket_path(state: Path) -> Path:
    """Where the client looks for Outpost's gateway socket when Outpost's state folder is *state*."""
    return state / "gateway" / "gateway.sock"


def _socket_folder(state: Path) -> Path:
    folder = gateway_socket_path(state).parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    return folder


@contextmanager
def silent_socket(state: Path) -> Iterator[Path]:
    """The gateway socket of *state*, accepting connections (the kernel completes them) and never answering one."""
    _socket_folder(state)
    path = gateway_socket_path(state)
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(str(path))
        s.listen(16)
        try:
            yield path
        finally:
            path.unlink(missing_ok=True)


def stale_socket(state: Path) -> Path:
    """A socket file at the gateway path that nothing listens on, as a stopped Outpost leaves behind."""
    _socket_folder(state)
    path = gateway_socket_path(state)
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(str(path))
    return path


@contextmanager
def denied_socket_folder(state: Path) -> Iterator[Path]:
    """The gateway socket of *state*, in a folder this process is denied (mode 0000) until the block ends.

    Root passes a folder's mode check, so a test using this skips when run as root."""
    path = gateway_socket_path(state)
    path.parent.mkdir(mode=0o700, parents=True)
    path.parent.chmod(0o000)
    try:
        yield path
    finally:
        path.parent.chmod(0o700)


@contextmanager
def tcp_squatter() -> Iterator[socket.socket]:
    """A TCP listener on the port Outpost's cockpit uses, as a squatting process would hold it; nothing it is sent is
    read, but ``accept`` (half a second's wait) shows whether anything connected."""
    import pytest

    from trailhead.outpost_lifecycle import DAEMON_PORT

    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", DAEMON_PORT))
        except OSError:
            pytest.skip(f"127.0.0.1:{DAEMON_PORT} is in use on this host, so a squatter cannot be set up")
        s.listen(8)
        s.settimeout(0.5)
        yield s


def short_state_dir() -> Path:
    """A fresh folder whose gateway socket path fits in a socket address (about 100 bytes)."""
    return Path(tempfile.mkdtemp(prefix="gw-"))


def runner_env(
    outpost_state: Path, *, trailhead_state: Path | None = None, extra: dict[str, str] | None = None
) -> dict[str, str]:
    """The environment a test entry point runs in: Outpost's state dir, and this checkout importable."""
    env = {**os.environ, "OUTPOST_STATE_DIR": str(outpost_state), "PYTHONPATH": str(REPO_ROOT)}
    if trailhead_state is not None:
        env["TRAILHEAD_STATE_DIR"] = str(trailhead_state)
    env.update(extra or {})
    return env


@dataclass
class Seen:
    method: str
    path: str
    headers: dict[str, str]
    body: str
    raw: bytes = b""


class _UnixHTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        """A caller that hung up before a held answer is not an error to print: on a unix socket the late write fails
        at once, and the traceback would land in whichever test is capturing stderr by then."""
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "outpost", 0


@contextmanager
def unix_http_server(state: Path, handler: type[BaseHTTPRequestHandler]) -> Iterator[None]:
    """Serve *handler* on the gateway socket of *state*, as Outpost does."""
    _socket_folder(state)
    server = _UnixHTTPServer(str(gateway_socket_path(state)), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()


@dataclass
class StubOutpost:
    """Loopback Outpost on the gateway socket of *state* (default: the test process's ``OUTPOST_STATE_DIR``): records
    every request in ``requests`` and answers each with ``reply``, ``(status, JSON body)``."""

    state: Path | None = None
    reply: tuple[int, object] = (200, {"ok": True})
    requests: list[Seen] = field(default_factory=list)

    def __post_init__(self) -> None:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                stub.requests.append(
                    Seen(
                        self.command,
                        self.path,
                        {k.lower(): v for k, v in self.headers.items()},
                        raw.decode(errors="replace"),
                        raw,
                    )
                )
                status, body = stub.reply
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = _answer

        if self.state is None:
            self.state = Path(os.environ["OUTPOST_STATE_DIR"])
        _socket_folder(self.state)
        self.socket_path = gateway_socket_path(self.state)
        self._server = _UnixHTTPServer(str(self.socket_path), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "StubOutpost":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._server.shutdown()
        self._server.server_close()
        self.socket_path.unlink(missing_ok=True)

