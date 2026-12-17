"""A real Outpost for the seam tests that run trailhead's commands against one.

``real_outpost`` starts ``node --import tsx server/index.ts`` from the Outpost checkout on a free loopback port with
a temp state directory and a temp camp layout of two workspaces; ``run_fake_harness`` runs shell steps as children of a
``claude``-named process, so the commands find a harness ancestor. Credentials here are throwaway values minted by the
temp Outpost, and nothing prints one.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ._gateway_support import REPO_ROOT, free_port, gateway_socket_path, runner_env, short_state_dir
from ._harness_process_support import make_fake_harness

GROUP = "e2e"
W1, W2 = "ws-one", "ws-two"


@dataclass(frozen=True)
class Camp:
    state: Path
    w1: Path
    w2: Path
    elsewhere: Path


def make_camp(root: Path) -> Camp:
    state = root / "camp"
    dirs = {}
    for slug in (W1, W2):
        d = state / GROUP / "worktrees" / slug
        d.mkdir(parents=True)
        (d / "manifest.json").write_text("{}")
        dirs[slug] = d
    elsewhere = root / "elsewhere"
    elsewhere.mkdir()
    return Camp(state, dirs[W1], dirs[W2], elsewhere)



def outpost_checkout() -> Path:
    """The Outpost checkout: ``TRAILHEAD_REAL_OUTPOST_CHECKOUT``, else the sibling a camp workspace has."""
    path = Path(os.environ.get("TRAILHEAD_REAL_OUTPOST_CHECKOUT") or REPO_ROOT.parent / "outpost")
    if not (path / "server" / "index.ts").is_file():
        raise AssertionError(f"no Outpost checkout at {path}; set TRAILHEAD_REAL_OUTPOST_CHECKOUT")
    return path


@dataclass(frozen=True)
class RealOutpost:
    port: int
    state: Path
    log: Path
    camp_state: Path | None = None

    @property
    def db_path(self) -> Path:
        """Where this Outpost keeps its database: its ``db`` folder, or beside the credential folders for an older
        one."""
        folder = self.state / "db" / "state.db"
        return folder if folder.exists() else self.state / "state.db"

    def registry_workspaces(self) -> list[tuple[str, str | None]]:
        """``(session_id, workspace)`` for every live workspace-session client."""
        db = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        try:
            return db.execute(
                "SELECT session_id, workspace FROM broker_clients "
                "WHERE principal_kind = 'workspace-session' AND revoked_at IS NULL ORDER BY session_id"
            ).fetchall()
        finally:
            db.close()

    def credential_files(self) -> list[Path]:
        return sorted((self.state / "sessions").glob("*/gateway-client.json"))

def outpost_serves_gateway_socket(checkout: Path) -> bool:
    """Whether the Outpost checkout serves the gateway on a unix socket; one from before that has only TCP."""
    return (checkout / "server" / "gateway" / "socket.ts").is_file()


def _health_ok(port: int) -> bool:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{port}/health", timeout=1
        ) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False



@contextmanager
def real_outpost(
    root: Path, camp: Camp, *, extra_env: dict[str, str] | None = None
) -> Iterator[RealOutpost]:
    """A real Outpost: ``node --import tsx server/index.ts`` on a free port, temp state, temp camp layout.

    Its state folder is a short one (the gateway socket path under it has to fit in a socket address). Waits for
    ``/health``, the registration authority file and, when the checkout serves one, the gateway socket, failing early
    if the process exits.
    *extra_env* is added to the Outpost process's environment.
    """
    checkout = outpost_checkout()
    port, sites_port = free_port(), free_port()
    state = short_state_dir()
    home = root / "outpost-home"
    home.mkdir()
    log = root / "outpost.log"
    env = {
        **os.environ,
        "HOME": str(home),
        "OUTPOST_STATE_DIR": str(state),
        "OUTPOST_CONFIG_DIR": str(root / "outpost-config"),
        "CAMP_STATE_DIR": str(camp.state),
        "HTTP_PORT": str(port),
        "SITES_PORT": str(sites_port),
        "NODE_OPTIONS": "--no-experimental-webstorage",
        **(extra_env or {}),
    }
    with log.open("wb") as sink:
        proc = subprocess.Popen(
            ["node", "--import", "tsx", "server/index.ts"], cwd=checkout, env=env, stdout=sink, stderr=sink
        )
    try:
        deadline = time.monotonic() + 60
        # A checkout from before the gateway socket answers on TCP only.
        has_socket = outpost_serves_gateway_socket(checkout)
        while not (
            _health_ok(port)
            and (state / "registration" / "credential").exists()
            and (not has_socket or gateway_socket_path(state).exists())
        ):
            if proc.poll() is not None:
                raise AssertionError(
                    f"Outpost exited {proc.returncode} before answering; log:\n{log.read_text()[-2000:]}"
                )
            if time.monotonic() > deadline:
                raise AssertionError(f"Outpost did not answer on {port} in 60s; log:\n{log.read_text()[-2000:]}")
            time.sleep(0.1)
        yield RealOutpost(port, state, log, camp.state)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        shutil.rmtree(state, ignore_errors=True)


def step_env(root: Path, outpost: RealOutpost) -> dict[str, str]:
    """The environment the trailhead side runs in: where Outpost's state is, and a scratch trailhead state."""
    return runner_env(outpost.state, trailhead_state=root / "trailhead-state", extra={"PYTHONPATH": str(REPO_ROOT)})


def _parse_sections(out: str) -> dict[str, str]:
    """The output of a script that wrote ``@@name`` before each step, by step name."""
    text: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in out.splitlines():
        if line.startswith("@@"):
            current = text.setdefault(line[2:], [])
        elif current is not None:
            current.append(line)
    return {name: "\n".join(lines) for name, lines in text.items()}


def run_fake_harness(
    root: Path, name: str, cwd: Path, steps: list[tuple[str, str]], env: dict[str, str]
) -> dict[str, str]:
    """Run *steps* — ``(name, shell command)`` — as children of a ``claude``-named process started in *cwd*.

    Each step's combined output, then ``rc=<n>``, lands in the section of its name.
    """
    launcher = make_fake_harness(root / name)
    script = "; ".join(f'echo "@@{n}"; {cmd} 2>&1; echo "rc=$?"' for n, cmd in steps)
    proc = subprocess.run([str(launcher), "-c", script], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)
    return _parse_sections(proc.stdout)

