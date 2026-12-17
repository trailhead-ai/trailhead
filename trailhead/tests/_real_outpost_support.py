"""A real Outpost for the seam tests that run trailhead's commands against one.

``real_outpost`` starts ``node --import tsx server/index.ts`` from the Outpost checkout on a free loopback port with
a temp state directory and a temp camp layout of two workspaces. Credentials here are throwaway values minted by the
temp Outpost, and nothing prints one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ._gateway_support import REPO_ROOT, free_port, gateway_socket_path, short_state_dir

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
    ``/health`` and the gateway socket, failing early if the process exits.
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
        while not (_health_ok(port) and gateway_socket_path(state).exists()):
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

