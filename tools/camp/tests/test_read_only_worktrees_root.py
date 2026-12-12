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
import errno
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from ._helpers import CLI_CAMP
from .test_task_wrapper import Scenario

pytestmark = pytest.mark.skipif(
    os.geteuid() == 0, reason="chmod does not bind root, so a read-only root proves nothing"
)


@pytest.fixture
def sc(tmp_path):
    # Commands that re-enter a workspace spawn a detached `camp setup --background` the test never
    # waits for. It can recreate `state/` under its tmp_path after pytest removes it, and the next
    # case is then handed the same numbered folder. Each scenario gets its own fresh root so a stale
    # `state/` cannot be there.
    return Scenario(Path(tempfile.mkdtemp(prefix="sc-", dir=tmp_path)))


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


# The guard probes by writing: a sandbox (macOS Seatbelt, Linux Landlock) can deny writes
# that access(2) still reports as allowed. Landlock is that same kind of restriction on
# Linux and needs no privilege, so the child applies it to itself before running the guard.

_LANDLOCK_CHILD = """
import ctypes, os, sys
from pathlib import Path

root = Path(sys.argv[1])
libc = ctypes.CDLL(None, use_errno=True)
WRITES = (1 << 1) | (1 << 4) | (1 << 5) | (1 << 7) | (1 << 8)  # write file, rm dir/file, mkdir, create
attr = ctypes.c_uint64(WRITES)
fd = libc.syscall(444, ctypes.byref(attr), ctypes.sizeof(attr), 0)
if fd < 0:
    sys.exit(77)
libc.prctl(38, 1, 0, 0, 0)
if libc.syscall(446, fd, 0) != 0:
    sys.exit(77)

from camp.provision.reconcile import ReconcileError, require_writable_worktrees_root

print("access", os.access(root, os.W_OK | os.X_OK))
try:
    (root / "probe").write_text("x")
    print("direct write allowed")
except OSError:
    print("direct write denied")
try:
    require_writable_worktrees_root("remove", "s1", root / "s1")
    print("guard passed")
except ReconcileError as e:
    print("guard refused", root in [Path(p) for p in str(e).split() if p.startswith("/")] or str(root) in str(e))
"""


def test_the_guard_refuses_a_root_a_sandbox_denies_writes_to_though_access_reports_it_writable(tmp_path):
    root = tmp_path / "worktrees"
    root.mkdir()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}

    r = subprocess.run(
        [sys.executable, "-c", _LANDLOCK_CHILD, str(root)],
        capture_output=True, text=True, env=env, timeout=60,
    )

    if r.returncode == 77:
        pytest.skip("Landlock is not available here, so there is no sandbox to deny the write")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["access True", "direct write denied", "guard refused True"]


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
    "sync": ["sync", "--group", "g"],
    "rebase": ["rebase", "--name", "s1", "--group", "g"],
    "env status": ["env", "status"],
    "group re-wiring an existing group": ["group", "g"],
    "groups": ["groups"],
    "remove --dry-run": ["remove", "--dry-run", "--force", "--name", "s1", "--group", "g"],
}


def _workspace_with_a_wrapper(sc):
    sc.define_task(phase="activate", required=False)
    sc.new(sc.wrapper_json())
    return _root(sc)


def _with_a_sibling_workspace(sc):
    from camp.provision.reconcile import reconcile_worktree

    root = _workspace_with_a_wrapper(sc)
    record = _record(sc)
    reconcile_worktree(_group(sc), "s2", env=sc.env_with(None))
    return root, root / "s2", record


def _tree(path: Path):
    """Every entry under *path* with its size, mtime and inode."""
    return sorted(
        (str(p.relative_to(path)), p.lstat().st_size, p.lstat().st_mtime_ns, p.lstat().st_ino)
        for p in [path, *path.rglob("*")]
    )


@pytest.mark.needs_process_table
@pytest.mark.parametrize("argv", WORKS.values(), ids=WORKS.keys())
def test_a_reachable_subcommand_works_with_a_read_only_root(sc, argv):
    root, sibling, record = _with_a_sibling_workspace(sc)
    before = (sorted(p.name for p in root.iterdir()), _snapshot(record), _tree(sibling))

    with read_only_root(root):
        r = sc.camp(*argv)

    assert r.returncode == 0, r.stderr
    assert (sorted(p.name for p in root.iterdir()), _snapshot(record), _tree(sibling)) == before


def test_doctor_reports_the_same_with_a_read_only_root_as_with_a_writable_one(sc):
    root, sibling, _ = _with_a_sibling_workspace(sc)
    writable = sc.camp("doctor")
    before = (sorted(p.name for p in root.iterdir()), _tree(sibling))

    with read_only_root(root):
        r = sc.camp("doctor")

    assert (r.returncode, r.stdout) == (writable.returncode, writable.stdout)
    assert (sorted(p.name for p in root.iterdir()), _tree(sibling)) == before


def test_foreach_refuses_a_central_workspace_without_changing_the_root(sc):
    root, sibling, _ = _with_a_sibling_workspace(sc)
    before = (sorted(p.name for p in root.iterdir()), _tree(sibling))

    with read_only_root(root):
        r = sc.camp_cli("foreach", "--name", "s1", "true")

    assert r.returncode != 0
    assert "no worktree found for slug 's1'" in r.stderr
    assert (sorted(p.name for p in root.iterdir()), _tree(sibling)) == before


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


@pytest.mark.parametrize("failure", [errno.ENOSPC, errno.EDQUOT, errno.EMFILE])
def test_remove_proceeds_on_a_root_access_calls_writable_when_the_probe_cannot_be_created(sc, monkeypatch, failure):
    root = _workspace_with_a_wrapper(sc)
    ws = sc.ws_dir()

    def no_room(*args, **kwargs):
        raise OSError(failure, os.strerror(failure))

    monkeypatch.setattr("camp.provision.reconcile.tempfile.mkstemp", no_room)
    r = sc.camp("remove", "--force", "--name", "s1", "--group", "g")

    assert "Traceback" not in r.stderr
    assert r.returncode == 0, r.stderr
    assert not ws.exists()
    assert not (root / "s1.task-wrapper.json").exists()


def test_remove_refuses_naming_the_root_when_the_probe_file_cannot_be_deleted(sc, monkeypatch):
    root = _workspace_with_a_wrapper(sc)
    ws = sc.ws_dir()
    real_unlink = os.unlink

    def refuse_probe(path, *args, **kwargs):
        if Path(path).name.startswith(".camp-write-probe-"):
            raise PermissionError(errno.EACCES, "denied", str(path))
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr("camp.provision.reconcile.os.unlink", refuse_probe)
    r = sc.camp("remove", "--force", "--name", "s1", "--group", "g")

    assert "Traceback" not in r.stderr
    assert r.returncode != 0
    assert str(root) in r.stderr
    assert ws.is_dir() and (ws / "m1").is_dir()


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
    _workspace_with_a_wrapper(sc)
    ws = sc.ws_dir()

    r = subprocess.run(
        [sys.executable, str(CLI_CAMP), "worktree-cleanup", "--force"],
        cwd=ws / "m1", capture_output=True, text=True, env=sc.base_env, timeout=120,
    )

    assert r.returncode == 0, r.stderr
    assert not ws.exists()
