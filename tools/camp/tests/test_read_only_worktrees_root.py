"""Test contract: camp never writes the worktrees root from a re-run on an unchanged workspace.

A sandboxed workspace session may write only its group's `<worktrees>/.locks`
folder and the inject queues, so every camp subcommand it can reach must work
with the worktrees root read-only (mode 0555) except `.locks`, or refuse before
changing anything. The task-wrapper record `<slug>.task-wrapper.json` lives in
that root; a run writes it only when it is absent or holds a different wrapper.

Real disk under tmp_path, the root made read-only with chmod; chmod does not bind
root, so each read-only test skips there.
"""
from __future__ import annotations

import contextlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from ._helpers import CLI_CAMP
from .test_task_wrapper import Scenario

pytestmark = pytest.mark.skipif(
    os.geteuid() == 0, reason="chmod does not bind root, so a read-only root proves nothing"
)


@pytest.fixture
def sc(tmp_path):
    return Scenario(tmp_path)


def _group(sc):
    from camp.group.config import load_group

    return load_group(sc.cfg / "groups" / "g.toml")


def _root(sc) -> Path:
    return sc.ws_dir().parent


@contextlib.contextmanager
def read_only_root(root: Path):
    """The worktrees root without write permission; .locks keeps its own mode."""
    root.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        yield
    finally:
        root.chmod(stat.S_IRWXU)


def _record(sc) -> Path:
    ws = sc.ws_dir()
    return ws.parent / f"{ws.name}.task-wrapper.json"


def _snapshot(path: Path):
    st = path.stat()
    return path.read_bytes(), st.st_mtime_ns, st.st_ino


def test_reconcile_rerun_leaves_an_unchanged_record_alone_under_a_read_only_root(sc):
    from camp.provision.reconcile import reconcile_worktree

    sc.new(sc.wrapper_json())
    record = _record(sc)
    before = _snapshot(record)

    with read_only_root(_root(sc)):
        reconcile_worktree(_group(sc), "s1", env=sc.base_env)

    assert _snapshot(record) == before


def test_reseed_leaves_an_unchanged_record_alone_under_a_read_only_root(sc):
    from camp.provision.provision import seed_pending_workspace

    sc.new(sc.wrapper_json())
    record = _record(sc)
    before = _snapshot(record)

    with read_only_root(_root(sc)):
        seed_pending_workspace(_group(sc), "s1", env=sc.base_env)

    assert _snapshot(record) == before


def test_creation_writes_a_private_record_and_the_lock_folder(sc):
    from camp.provision.provision import seed_pending_workspace

    seed_pending_workspace(_group(sc), "s1", env=sc.env_with(sc.wrapper_json()))

    root = _root(sc)
    record = _record(sc)
    assert json.loads(record.read_text()) == {"task_wrapper": sc.wrapper_json()}
    assert record.stat().st_mode & 0o777 == 0o600
    assert (root / ".locks").is_dir()


def test_reconcile_creating_a_workspace_creates_the_lock_folder(sc):
    from camp.provision.reconcile import reconcile_worktree

    reconcile_worktree(_group(sc), "s2", env=sc.env_with(None))

    assert (sc.state / "g" / "worktrees" / ".locks").is_dir()


def test_a_record_that_differs_from_the_wrapper_being_recorded_is_rewritten(sc):
    from camp.provision.recorded_wrapper import record_sidecar

    sc.new(sc.wrapper_json())
    mpath = next(sc.state.rglob("manifest.json"))
    other = json.dumps(["/bin/true", "--"])

    record_sidecar(mpath, other)

    assert json.loads(_record(sc).read_text()) == {"task_wrapper": other}
    assert _record(sc).stat().st_mode & 0o777 == 0o600


def test_a_manifest_only_wrapper_still_raises_with_a_read_only_root(sc):
    from camp.group.manifest import ManifestError
    from camp.provision.reconcile import reconcile_worktree

    sc.new(None)
    mpath = next(sc.state.rglob("manifest.json"))
    data = json.loads(mpath.read_text())
    data["task_wrapper"] = json.dumps(["/bin/sh", "-c", "true", "--"])
    mpath.write_text(json.dumps(data))

    with read_only_root(_root(sc)):
        with pytest.raises(ManifestError, match="task-wrapper.json"):
            reconcile_worktree(_group(sc), "s1", env=sc.base_env)

    assert not _record(sc).exists()


def test_an_unreadable_record_still_refuses_with_a_read_only_root(sc):
    from camp.group.manifest import ManifestError
    from camp.provision.reconcile import reconcile_worktree

    sc.new(sc.wrapper_json())
    _record(sc).write_text("{not json")

    with read_only_root(_root(sc)):
        with pytest.raises(ManifestError, match="cannot be read"):
            reconcile_worktree(_group(sc), "s1", env=sc.base_env)

    assert _record(sc).read_text() == "{not json"


# Every subcommand a sandboxed workspace session can reach, with the root read-only
# except .locks: it succeeds without touching the root, or refuses before any change.

WORKS = {
    "activate": ["activate", "m1", "--name", "s1", "--group", "g"],
    "activate --background": ["activate", "--background", "m1", "--name", "s1", "--group", "g"],
    "setup": ["setup", "s1", "--group", "g"],
    "setup --background": ["setup", "--background", "s1", "--group", "g"],
    "status": ["status", "--name", "s1", "--group", "g"],
    "list": ["list", "--group", "g"],
    "pwd": ["pwd", "s1", "--group", "g"],
    "stop": ["stop", "s1", "--group", "g"],
    "new re-entering an existing workspace": ["new", "s1", "--group", "g", "--no-session", "--json"],
    "remove --dry-run": ["remove", "--dry-run", "--force", "--name", "s1", "--group", "g"],
}


def _workspace_with_a_wrapper(sc):
    sc.define_task(phase="activate", required=False)
    sc.new(sc.wrapper_json())
    return _root(sc)


@pytest.mark.parametrize("argv", WORKS.values(), ids=WORKS.keys())
def test_a_reachable_subcommand_works_with_a_read_only_root(sc, argv):
    root = _workspace_with_a_wrapper(sc)
    before = (sorted(p.name for p in root.iterdir()), _snapshot(_record(sc)))

    with read_only_root(root):
        r = sc.camp(*argv)

    assert r.returncode == 0, r.stderr
    assert (sorted(p.name for p in root.iterdir()), _snapshot(_record(sc))) == before


def test_remove_refuses_before_changing_anything_when_the_root_is_read_only(sc):
    root = _workspace_with_a_wrapper(sc)
    ws = sc.ws_dir()
    (manifest,) = sc.state.rglob("manifest.json")
    manifest_bytes = manifest.read_bytes()
    before = sorted(p.name for p in root.iterdir())

    with read_only_root(root):
        r = sc.camp("remove", "--force", "--name", "s1", "--group", "g")

    assert r.returncode != 0
    assert str(root) in r.stderr
    assert "outside the sandbox" in r.stderr
    assert manifest.read_bytes() == manifest_bytes
    assert ws.is_dir() and (ws / "m1").is_dir()
    assert sorted(p.name for p in root.iterdir()) == before


def test_remove_still_tears_a_workspace_down_when_the_root_is_writable(sc):
    root = _workspace_with_a_wrapper(sc)
    ws = sc.ws_dir()

    r = sc.camp("remove", "--force", "--name", "s1", "--group", "g")

    assert r.returncode == 0, r.stderr
    assert not ws.exists()
    assert not (root / "s1.task-wrapper.json").exists()


def test_worktree_cleanup_refuses_before_changing_anything_when_the_root_is_read_only(sc):
    root = _workspace_with_a_wrapper(sc)
    ws = sc.ws_dir()
    (manifest,) = sc.state.rglob("manifest.json")
    manifest_bytes = manifest.read_bytes()
    before = sorted(p.name for p in root.iterdir())

    with read_only_root(root):
        r = subprocess.run(
            [sys.executable, str(CLI_CAMP), "worktree-cleanup", "--force"],
            cwd=ws / "m1", capture_output=True, text=True, env=sc.base_env, timeout=120,
        )

    assert r.returncode != 0
    assert str(root) in r.stderr
    assert "outside the sandbox" in r.stderr
    assert manifest.read_bytes() == manifest_bytes
    assert ws.is_dir() and (ws / "m1").is_dir()
    assert sorted(p.name for p in root.iterdir()) == before


def test_worktree_cleanup_still_tears_a_workspace_down_when_the_root_is_writable(sc):
    root = _workspace_with_a_wrapper(sc)
    ws = sc.ws_dir()

    r = subprocess.run(
        [sys.executable, str(CLI_CAMP), "worktree-cleanup", "--force"],
        cwd=ws / "m1", capture_output=True, text=True, env=sc.base_env, timeout=120,
    )

    assert r.returncode == 0, r.stderr
    assert not ws.exists()
