"""camp remove (alias rm) CLI integration: wiring to reconcile_break.

`_cmd_break_group_cli` → `_cmd_remove_group_cli`, dispatched by the
canonical `remove` verb (alias `rm`). The handler makes NO `lore finish`/`lore
flush` call; its one session precondition is that no Claude conversation is
running, in tmux or not, rooted in the workspace.
Confinement (remove only under state_dir("camp")/<group>/<slug>)
and the dirty-tree block (refuse unless --force) are retained. reconcile_break
acquires the slug-scoped reconcile lock so two concurrent removals of the same
slug serialize instead of racing the manifest write (TOCTOU close, Security
finding).

Test contract:
1. camp remove <slug> removes only paths under state_dir/<group>/<slug>; the
   manifest is gone on success and canonical repos outside the state dir are
   untouched.
2. No `lore` subprocess/call is made; a parked conversation never blocks removal
   and a running one, in tmux or not, does (see TestCampRemoveSessionGuard), after which
   the workspace's tmux session is stopped and processes still rooted in it are
   killed (see TestCampRemoveStopsTheWorkspaceSession,
   TestCampRemoveReapsWhatIsStillRootedInTheWorkspace).
3. `rm` alias dispatches to the same handler as `remove`; a dirty worktree
   blocks removal without --force.
4. reconcile_break acquires the reconcile lock — the slug .reconcile.lock is
   HELD during break (a concurrent acquire is denied).

Pattern: fake-git + tmp_path + CAMP_STATE_DIR/CAMP_CONFIG_DIR (no real
~/.claude touched; no real claude exec needed for remove).
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from ._helpers import camp_state_env, copy_executable, init_git_repo, run_camp

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
_CLI_CAMP = _PLUGIN_DIR / "cli" / "camp"

if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

#: The hermetic harness stand-ins, addressed by path so the reuse is
#: unambiguous under any invocation (same pattern as test_statelessness.py).
_STUB_SOURCE = Path(__file__).resolve().parent / "_harness_stub.py"
_stub_spec = importlib.util.spec_from_file_location("camp_tests_harness_stub", _STUB_SOURCE)
assert _stub_spec and _stub_spec.loader, _STUB_SOURCE
_stub = importlib.util.module_from_spec(_stub_spec)
sys.modules[_stub_spec.name] = _stub
_stub_spec.loader.exec_module(_stub)


def _load_cli_module():
    """Import the CLI command-group module holding the remove handler.

    `_cmd_remove_group_cli` moved out of the monolithic `cli/camp` into the
    `camp.cli.lifecycle` command-group module (setup/remove).
    """
    return importlib.import_module("camp.cli.lifecycle")


def _wait_provisioned(manifest_path: Path, members: list[str], timeout: float = 20.0) -> None:
    """Poll the manifest until all named members reach 'ready' state."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            data = json.loads(manifest_path.read_text())
            states = {m["name"]: m["provision_state"] for m in data["members"]}
            if all(states.get(m) == "ready" for m in members):
                return
        except Exception:
            pass
        time.sleep(0.1)
    # Let the test surface the actual state
    data = json.loads(manifest_path.read_text())
    states = {m["name"]: m["provision_state"] for m in data["members"]}
    assert all(states.get(m) == "ready" for m in members), (
        f"Worktrees not ready after {timeout}s: {states}"
    )


def _provision_removable_workspace(
    tmp_path: Path, monkeypatch, *, group_name: str = "rmgroup", slug: str = "ws-slug"
) -> dict:
    """CLI environment with two real git repos + a provisioned workspace.

    Waits for the background provisioner to complete so member worktrees
    exist on disk before returning — required for dirty-block tests.

    Plain function (not a fixture) so a test that needs several independent
    removable workspaces in one test body — one per window-record state,
    say — can call it more than once with a distinct *tmp_path* subdir and
    *slug*, rather than only ever getting the one instance pytest hands a
    fixture-consuming test.
    """
    config_dir = tmp_path / "camp-config"
    groups_dir = config_dir / "groups"
    groups_dir.mkdir(parents=True, exist_ok=True)
    state_dir = tmp_path / "camp-state"
    state_dir.mkdir(parents=True, exist_ok=True)

    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    init_git_repo(repo_a, origin=True)
    init_git_repo(repo_b, origin=True)

    env = {**os.environ}
    env["CAMP_CONFIG_DIR"] = str(config_dir)
    env["CAMP_STATE_DIR"] = str(state_dir)
    # Pin BOTH harness seams the derived teardown guard reads — the transcript
    # store and the live-session probe — so no test can answer from a real
    # ~/.claude or a real `claude` on the developer's PATH.
    env.update(_stub.harness_env(tmp_path, path=env.get("PATH", "")))
    agents_file = _stub.fake_agents_file(tmp_path)

    # Author the group in-process: this wants it on disk, not the fact that a
    # separate interpreter wrote it. Every `camp remove` a test then runs —
    # the subject here — is still a real subprocess.
    r = run_camp(
        ["group", group_name, "--member", f"repo_a={repo_a}", "--member", f"repo_b={repo_b}"],
        env=env,
    )
    assert r.returncode == 0, f"group authoring failed: {r.stderr}"

    # Bring the workspace up, then run the provisioning the detached
    # background process would have run — here, synchronously. `camp new`
    # normally spawns that process and returns, leaving the caller to poll
    # the manifest until the member worktrees appear; doing the same work
    # inline removes both the extra interpreter and the polling latency, and
    # leaves the same workspace on disk — held by
    # `test_synchronous_provisioning_lands_the_workspace_the_detached_route_lands`.
    # `--no-session`: this needs the workspace provisioned, not the tmux
    # session `camp new` now creates by default.
    import camp.provision.provision as provision
    from camp.group.config import load_group
    from camp.provision.lifecycle import cmd_setup_group

    monkeypatch.setattr(provision, "spawn_detached_provisioner", lambda **kw: None)
    r2 = run_camp(
        ["new", slug, "--group", group_name, "--no-session"],
        env={**env, "CAMP_TEST_NO_EXEC": "1"},
    )
    assert r2.returncode == 0, f"camp new failed: {r2.stderr}"
    cmd_setup_group(load_group(groups_dir / f"{group_name}.toml"), slug, env=env)

    ws_dir = state_dir / group_name / "worktrees" / slug

    return {
        "env": env,
        "config_dir": config_dir,
        "state_dir": state_dir,
        "repo_a": repo_a,
        "repo_b": repo_b,
        "ws_dir": ws_dir,
        "tmp_path": tmp_path,
        "agents_file": agents_file,
        "group_name": group_name,
        "slug": slug,
    }


@pytest.fixture()
def remove_env(tmp_path: Path, monkeypatch):
    return _provision_removable_workspace(tmp_path, monkeypatch)


def _camp(remove_env, *args, extra_env=None):
    env = {**remove_env["env"]}
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(_CLI_CAMP), *args],
        capture_output=True,
        text=True,
        env=env,
    )


def _manifest_path(remove_env, slug="ws-slug"):
    return remove_env["state_dir"] / "rmgroup" / "worktrees" / slug / "manifest.json"


class TestCampRemoveSuccess:
    @pytest.mark.needs_process_table
    def test_remove_deletes_a_craft_runs_folder_that_is_not_a_member(self, remove_env):
        """A full teardown takes the workspace's non-member craft-runs/ folder with it."""
        run = remove_env["ws_dir"] / "craft-runs" / "20261204T223100Z-a1b2c3"
        run.mkdir(parents=True)
        (run / "run.json").write_text("{}")

        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert not run.exists()
        assert not remove_env["ws_dir"].exists()

    @pytest.mark.needs_process_table
    def test_remove_only_touches_paths_under_state_dir(self, remove_env):
        """camp remove removes only paths under state_dir/<group>/<slug>; the
        canonical member repos (outside the state dir) are untouched."""
        ws_dir = remove_env["ws_dir"]
        repo_a = remove_env["repo_a"]
        repo_b = remove_env["repo_b"]
        assert ws_dir.is_dir(), "workspace dir should exist before remove"

        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, f"camp remove failed: {r.stderr}"

        assert not ws_dir.exists(), "the workspace dir under state_dir must be removed"
        # Canonical repos (outside state_dir) must be untouched.
        assert (repo_a / "README.md").is_file(), "canonical repo_a must be untouched"
        assert (repo_b / "README.md").is_file(), "canonical repo_b must be untouched"

    @pytest.mark.needs_process_table
    def test_remove_group_flag_without_positional_resolves_slug_from_cwd(self, remove_env):
        """`camp rm --group <name>` with NO positional slug must not eat the
        `--group` flag as the slug — it resolves the slug from cwd instead
        (run from inside a member worktree of the workspace)."""
        wt_a = remove_env["ws_dir"] / "repo_a"
        assert wt_a.is_dir(), "provisioned member worktree should exist"
        env = {**remove_env["env"]}
        r = subprocess.run(
            [sys.executable, str(_CLI_CAMP), "rm", "--group", "rmgroup"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(wt_a),
        )
        assert r.returncode == 0, (
            f"camp rm --group <name> from inside the workspace should exit 0.\n"
            f"stdout: {r.stdout}\nstderr: {r.stderr}"
        )
        assert not _manifest_path(remove_env).exists(), (
            "the cwd-resolved workspace should have been removed"
        )

    @pytest.mark.needs_process_table
    def test_remove_name_flag_resolves_slug(self, remove_env):
        """camp remove --name <slug> uses the --name flag to resolve the slug."""
        r = _camp(remove_env, "remove", "--name", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, (
            f"camp remove --name <slug> should exit 0.\n"
            f"stdout: {r.stdout}\nstderr: {r.stderr}"
        )

    @pytest.mark.needs_process_table
    def test_remove_announces_removed_slug(self, remove_env):
        """camp remove output names the slug that was removed."""
        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")
        combined = r.stdout + r.stderr
        assert "ws-slug" in combined, (
            f"camp remove output should mention the slug.\n"
            f"stdout: {r.stdout}\nstderr: {r.stderr}"
        )


class TestCampRemoveAliasParity:
    @pytest.mark.needs_process_table
    def test_rm_alias_removes_the_workspace(self, remove_env):
        """`camp rm <slug>` (alias) dispatches to the same handler: it exits 0
        and removes the manifest, same as `camp remove`."""
        manifest = _manifest_path(remove_env)
        assert manifest.is_file()
        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, (
            f"camp rm (alias) should exit 0 on a clean workspace.\n"
            f"stdout: {r.stdout}\nstderr: {r.stderr}"
        )
        assert not manifest.exists(), "camp rm (alias) should remove the manifest"


class TestCampRemoveDirtyBlock:
    def _make_dirty(self, remove_env):
        """Write an uncommitted file into the repo_a worktree.

        The worktree must be there: every test below asserts that a *dirty*
        worktree changes what `camp remove` does, and a silent no-op here
        would leave them asserting that against a clean one — passing for the
        wrong reason, whatever provisioning did.
        """
        worktree_a = remove_env["ws_dir"] / "repo_a"
        assert worktree_a.is_dir(), (
            f"the repo_a member worktree should be provisioned at {worktree_a}; "
            "without it these tests would assert the dirty-block against a clean tree"
        )
        (worktree_a / "dirty.txt").write_text("uncommitted change\n")

    @pytest.mark.needs_process_table
    def test_a_refused_dirty_removal_has_killed_nothing(self, remove_env, reaper):
        """The dirty-tree refusal comes before the tmux stop and the process
        kill: a rejected removal has torn nothing down."""
        self._make_dirty(remove_env)
        leaked = _spawn(
            reaper,
            [str(_copy_of("sh", "leaky", remove_env["tmp_path"])), *_IDLE],
            cwd=remove_env["ws_dir"],
        )

        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")

        assert r.returncode != 0, r.stderr
        assert "dirty" in r.stderr, r.stderr
        assert leaked.poll() is None, "the leaked process must survive a refused removal"
        assert remove_env["ws_dir"].is_dir()

    def test_dirty_worktree_succeeds_with_force(self, remove_env):
        """camp remove --force succeeds even when the worktree is dirty."""
        self._make_dirty(remove_env)
        r = _camp(remove_env, "remove", "--force", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, (
            f"camp remove --force should exit 0 on a dirty worktree.\n"
            f"stdout: {r.stdout}\nstderr: {r.stderr}"
        )

class TestCampRemoveUnknownSlug:
    @pytest.mark.needs_process_table
    def test_unknown_slug_error_is_legible(self, remove_env):
        """camp remove <unknown-slug> error message names the missing slug."""
        r = _camp(remove_env, "remove", "no-such-slug", "--group", "rmgroup")
        combined = r.stdout + r.stderr
        assert (
            "no-such-slug" in combined
            or "manifest" in combined.lower()
            or "not found" in combined.lower()
        ), (
            f"unknown-slug error should name the slug or explain what's missing.\n"
            f"stdout: {r.stdout}\nstderr: {r.stderr}"
        )


@pytest.mark.needs_process_table
class TestCampRemoveInvokesReconcileBreak:
    def test_remove_reaches_reconcile_break_confinement(self, remove_env):
        """camp remove reachability: reconcile_break's confinement is exercised
        through the camp remove CLI path. A manifest with an old-layout path
        triggers a legible error, confirming the real reconcile_break is called
        (not the stub).
        """
        from camp.group.manifest import write_central_manifest, manifest_path_for

        env = {"CAMP_STATE_DIR": str(remove_env["state_dir"])}
        mpath = manifest_path_for("rmgroup", "ws-slug", env=env)

        # Overwrite manifest with an old-layout worktree_path to trigger LegacyLayoutError
        # (which only reconcile_break checks — the stub never reads the manifest)
        old_layout_path = str(remove_env["repo_a"] / ".claude" / "worktrees" / "ws-slug" / "repo_a")
        data = json.loads(mpath.read_text())
        data["members"][0]["worktree_path"] = old_layout_path
        write_central_manifest(mpath, data)

        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")
        combined = r.stdout + r.stderr
        assert r.returncode != 0, "old-layout path should trigger a non-zero exit"
        assert (
            "legacy" in combined.lower()
            or "retired" in combined.lower()
            or "manually" in combined.lower()
        ), (
            f"camp remove should surface the LegacyLayoutError from reconcile_break.\n"
            f"stdout: {r.stdout}\nstderr: {r.stderr}"
        )


# ===========================================================================
# Structural: no lore / no session-liveness precondition in the remove path
# ===========================================================================


# ===========================================================================
# In-process: reconcile_break acquires the slug reconcile lock (TOCTOU close)
# ===========================================================================


def _make_group_config(name, members, *, branch_pattern="worktree-{slug}"):
    return {"group": {"name": name}, "members": members, "branch_pattern": branch_pattern}


def _camp_state_env(tmp_path: Path) -> dict[str, str]:
    # The derived teardown guard reads BOTH harness seams, so both have to be
    # hermetic here too — and the live probe has no permissive branch, so an
    # environment with no `claude` on PATH would refuse every removal rather
    # than answer. Give it the same stand-in the subprocess fixture uses.
    return {**camp_state_env(tmp_path), **_stub.harness_env(tmp_path)}


@pytest.fixture()
def inproc_group(tmp_path: Path, monkeypatch):
    """In-process group + env with the detached provisioner stubbed.

    Used for direct reconcile_break calls (lock-held + no-spurious-dir tests)."""
    import camp.provision.provision as provision

    monkeypatch.setattr(provision, "spawn_detached_provisioner", lambda **kw: None)

    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    init_git_repo(repo_a, origin=True)
    init_git_repo(repo_b, origin=True)
    group = _make_group_config(
        "removegroup",
        [
            {"name": "repo_a", "repo_root": str(repo_a), "bootstrap": [], "base": "origin/main"},
            {"name": "repo_b", "repo_root": str(repo_b), "bootstrap": [], "base": "origin/main"},
        ],
    )
    env = _camp_state_env(tmp_path)
    return {"group": group, "repo_a": repo_a, "repo_b": repo_b, "env": env, "tmp_path": tmp_path}


def _provision_inproc(g, slug):
    from camp.provision.provision import bring_up_workspace
    from camp.provision.lifecycle import cmd_setup_group

    bring_up_workspace(g["group"], slug, env=g["env"])
    cmd_setup_group(g["group"], slug, env=g["env"])


class TestReconcileBreakHoldsLock:
    def test_reconcile_break_holds_reconcile_lock(self, inproc_group, monkeypatch):
        """The slug-scoped .reconcile.lock is HELD across the removal: a
        concurrent (separate-fd) non-blocking acquire is denied while
        reconcile_break runs (serializes the TOCTOU race)."""
        import fcntl

        import camp.provision.reconcile as reconcile
        from camp.group.manifest import manifest_path_for, lock_path_for
        from camp.provision.reconcile import reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-lock")
        mpath = manifest_path_for("removegroup", "feat-lock", env=g["env"])
        lock_path = lock_path_for(mpath.parent)

        observed: dict[str, bool] = {}
        orig = reconcile._remove_worktree_for_member

        def probe(*args, **kwargs):
            fd = open(str(lock_path), "w")
            try:
                fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                # Acquired → reconcile_break is NOT holding the lock.
                observed["held"] = False
                fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
            except OSError:
                # Denied → reconcile_break holds the exclusive lock.
                observed["held"] = True
            finally:
                fd.close()
            return orig(*args, **kwargs)

        monkeypatch.setattr(reconcile, "_remove_worktree_for_member", probe)

        reconcile_break(g["group"], "feat-lock", env=g["env"])

        assert observed.get("held") is True, (
            "reconcile_break must hold the slug reconcile lock during removal"
        )

    def test_lock_survives_workspace_rmtree(self, inproc_group, monkeypatch):
        """The held lock must outlive the teardown rmtree of ws_dir.

        reconcile_break flocks the slug lock then rmtree's the workspace dir at
        the END of its critical section. If the lockfile lived INSIDE ws_dir, the
        rmtree would delete its inode, and a concurrent acquirer arriving in the
        rmtree→release window would mkdir + flock a brand-new inode and win the
        lock — zero mutual exclusion. We simulate that acquirer by probing
        EXACTLY as reconcile_lock does (mkdir the lock's parent, open, flock NB)
        immediately AFTER the real rmtree, while reconcile_break still holds the
        lock. With the lockfile outside ws_dir the probe must be DENIED."""
        import fcntl
        import shutil

        import camp.provision.reconcile as reconcile
        from camp.group.manifest import manifest_path_for, lock_path_for
        from camp.provision.reconcile import reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-rmtree")
        mpath = manifest_path_for("removegroup", "feat-rmtree", env=g["env"])
        lock_path = lock_path_for(mpath.parent)

        observed: dict[str, bool] = {}
        real_rmtree = shutil.rmtree

        def rmtree_then_probe(path, *args, **kwargs):
            real_rmtree(path, *args, **kwargs)  # delete ws_dir for real
            # Mimic a concurrent reconcile_lock acquirer to the letter.
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = open(str(lock_path), "w")
            try:
                fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                observed["denied"] = False  # got it → mutual exclusion broken
                fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
            except OSError:
                observed["denied"] = True  # blocked → lock survived rmtree
            finally:
                fd.close()

        monkeypatch.setattr(reconcile.shutil, "rmtree", rmtree_then_probe)

        reconcile_break(g["group"], "feat-rmtree", env=g["env"])

        assert observed.get("denied") is True, (
            "the slug lock must survive the workspace-dir rmtree — a "
            "concurrent acquirer must still be blocked after teardown"
        )

    def test_remove_unknown_slug_creates_no_workspace_dir(self, inproc_group):
        """Removing a nonexistent slug raises ManifestError WITHOUT pre-creating
        its workspace dir — the reconcile lock's mkdir must be guarded by a
        fail-fast manifest read (else a later `camp new <slug>` wrongly resumes a
        ghost workspace)."""
        from camp.group.manifest import ManifestError, workspace_dir
        from camp.provision.reconcile import reconcile_break

        g = inproc_group
        ws = workspace_dir("removegroup", "ghost-slug", env=g["env"])
        assert not ws.exists()
        with pytest.raises(ManifestError):
            reconcile_break(g["group"], "ghost-slug", env=g["env"])
        assert not ws.exists(), (
            "removing a nonexistent slug must not pre-create its workspace dir"
        )


class TestSlugLockReap:
    """A slug's lockfile must not outlive the slug. reconcile_break reaps
    <worktrees-root>/<slug>.lock on full teardown, while STILL HOLDING the
    flock — reconcile_lock's inode identity re-check is what keeps concurrent
    waiters correct across the unlink. A partial removal keeps the lockfile:
    the slug is still live."""

    def test_break_reaps_lockfile_on_full_teardown(self, inproc_group):
        from camp.group.manifest import manifest_path_for, lock_path_for
        from camp.provision.reconcile import reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-reap")
        mpath = manifest_path_for("removegroup", "feat-reap", env=g["env"])
        lock_path = lock_path_for(mpath.parent)
        assert lock_path.exists(), "provisioning should have created the slug lockfile"

        result = reconcile_break(g["group"], "feat-reap", env=g["env"])

        assert result["status"] == "ok"
        assert not lock_path.exists(), (
            "full teardown must reap the slug lockfile — it must not leak"
        )

    def test_full_teardown_leaves_no_lock_of_its_own_in_the_lock_folder(self, inproc_group):
        from camp.group.manifest import manifest_path_for
        from camp.provision.reconcile import reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-gone")
        _provision_inproc(g, "feat-stays")
        locks = manifest_path_for("removegroup", "feat-gone", env=g["env"]).parent.parent / ".locks"
        assert any(p.name.startswith("feat-gone") for p in locks.iterdir())

        reconcile_break(g["group"], "feat-gone", env=g["env"])

        left = sorted(p.name for p in locks.iterdir())
        assert left and all(n.startswith("feat-stays") for n in left), left

    def test_partial_failure_keeps_lockfile(self, inproc_group, monkeypatch):
        import camp.provision.reconcile as reconcile
        from camp.group.manifest import manifest_path_for, lock_path_for
        from camp.provision.reconcile import reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-partial")
        mpath = manifest_path_for("removegroup", "feat-partial", env=g["env"])
        lock_path = lock_path_for(mpath.parent)

        orig = reconcile._remove_worktree_for_member

        def fail_repo_b(member, *args, **kwargs):
            if member["name"] == "repo_b":
                raise RuntimeError("simulated removal failure")
            return orig(member, *args, **kwargs)

        monkeypatch.setattr(reconcile, "_remove_worktree_for_member", fail_repo_b)

        result = reconcile_break(g["group"], "feat-partial", env=g["env"])

        assert result["status"] == "ok_with_errors"
        assert lock_path.exists(), (
            "a partial removal leaves the slug live (manifest still lists the "
            "failed member) — the lockfile must stay"
        )

    def test_concurrent_break_reaps_stray_lock(self, inproc_group, monkeypatch):
        """Two racing removes: the loser passes the pre-lock exists() check,
        then finds the manifest gone once it acquires the lock. Its own acquire
        just re-created the lockfile for a dead slug — the ManifestError path
        must reap it, not leak it."""
        import shutil

        import camp.provision.reconcile as reconcile
        from camp.group.manifest import ManifestError, manifest_path_for, lock_path_for
        from camp.provision.reconcile import reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-race")
        mpath = manifest_path_for("removegroup", "feat-race", env=g["env"])
        ws_dir = mpath.parent
        lock_path = lock_path_for(ws_dir)

        def winner_finished_first(path):
            # Simulate the winning break completing between our exists() check
            # and our lock acquisition: manifest and workspace dir both gone.
            shutil.rmtree(ws_dir)
            raise ManifestError(f"camp: cannot read manifest at {path}: no such file")

        monkeypatch.setattr(reconcile, "read_central_manifest", winner_finished_first)

        with pytest.raises(ManifestError):
            reconcile_break(g["group"], "feat-race", env=g["env"])

        assert not lock_path.exists(), (
            "the losing break must reap the lockfile its own acquire re-created"
        )


class TestReconcileLockInodeRecheck:
    """reconcile_lock must re-validate inode identity after every flock: a
    waiter that blocked on an inode reconcile_break reaped holds a lock no
    newcomer can see, and must retry on the current file instead of
    proceeding."""

    def test_acquire_retries_when_lockfile_unlinked_while_blocked(
        self, tmp_path, monkeypatch
    ):
        import fcntl as fcntl_mod

        from camp.group import manifest

        ws_dir = tmp_path / "worktrees" / "slug-x"
        lock_path = manifest.lock_path_for(ws_dir)

        real_flock = fcntl_mod.flock
        ex_calls: list[int] = []

        def flock_simulating_reap(fd, op):
            real_flock(fd, op)
            if op == fcntl_mod.LOCK_EX:
                ex_calls.append(op)
                if len(ex_calls) == 1:
                    # As if the previous holder reaped the lockfile just before
                    # our flock returned: the fd now guards an orphaned inode.
                    lock_path.unlink()

        monkeypatch.setattr(manifest.fcntl, "flock", flock_simulating_reap)

        entered = False
        with manifest.reconcile_lock(ws_dir):
            entered = True

        assert entered
        assert len(ex_calls) == 2, (
            "acquire must detect the unlinked inode and retry on a fresh file"
        )
        assert lock_path.exists(), "the retry must have re-created the lockfile"

    def test_acquire_retries_when_lockfile_replaced_while_blocked(
        self, tmp_path, monkeypatch
    ):
        import fcntl as fcntl_mod

        from camp.group import manifest

        ws_dir = tmp_path / "worktrees" / "slug-y"
        lock_path = manifest.lock_path_for(ws_dir)

        real_flock = fcntl_mod.flock
        ex_calls: list[int] = []

        def flock_simulating_reap_and_recreate(fd, op):
            real_flock(fd, op)
            if op == fcntl_mod.LOCK_EX:
                ex_calls.append(op)
                if len(ex_calls) == 1:
                    # Reaped AND re-created by a newcomer: the path now points
                    # at a different inode than the one our fd holds.
                    lock_path.unlink()
                    lock_path.touch()

        monkeypatch.setattr(manifest.fcntl, "flock", flock_simulating_reap_and_recreate)

        entered = False
        with manifest.reconcile_lock(ws_dir):
            entered = True

        assert entered
        assert len(ex_calls) == 2, (
            "acquire must detect the inode swap and retry on the current file"
        )


def _stub_reconcile_break(monkeypatch, fake_break):
    """Stand in for the teardown itself. The workspace these tests name was
    never provisioned, so the refusals made ahead of it are stood in for too."""
    import camp.provision.reconcile as reconcile

    monkeypatch.setattr(reconcile, "preflight_break", lambda *a, **kw: None)
    monkeypatch.setattr(reconcile, "reconcile_break", fake_break)


class TestRemoveExitCode:
    """The remove handler must wire reconcile_break's status. Per-member
    removal failures return status='ok_with_errors'; reporting success + exit 0
    would tell a scripted caller teardown succeeded when it did not."""

    @pytest.mark.needs_process_table
    def test_total_removal_failure_exits_nonzero_empty_stdout(
        self, inproc_group, monkeypatch, capsys
    ):

        cli = _load_cli_module()
        g = inproc_group

        def fake_break(group, slug, *, env=None, force=False):
            return {
                "status": "ok_with_errors",
                "slug": slug,
                "removed": [],
                "errors": [
                    "repo_a: git worktree remove failed",
                    "repo_b: git worktree remove failed",
                ],
            }

        _stub_reconcile_break(monkeypatch, fake_break)

        with pytest.raises(SystemExit) as exc:
            cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)

        assert exc.value.code != 0, "total removal failure must exit nonzero"
        captured = capsys.readouterr()
        assert captured.out == "", "no success line on stdout when removal failed"
        assert "failed to remove" in captured.err
        assert "repo_a" in captured.err and "repo_b" in captured.err

    @pytest.mark.needs_process_table
    def test_partial_removal_failure_exits_nonzero(self, inproc_group, monkeypatch, capsys):

        cli = _load_cli_module()
        g = inproc_group

        def fake_break(group, slug, *, env=None, force=False):
            return {
                "status": "ok_with_errors",
                "slug": slug,
                "removed": ["repo_a"],
                "errors": ["repo_b: git worktree remove failed"],
            }

        _stub_reconcile_break(monkeypatch, fake_break)

        with pytest.raises(SystemExit) as exc:
            cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)

        assert exc.value.code != 0
        captured = capsys.readouterr()
        assert captured.out == "", "partial failure must not print a success line"
        assert "partially removed" in captured.err and "repo_a" in captured.err


# ===========================================================================
# Output contract: stdout carries the return path (first member repo_root)
# ONLY when the invoking cwd was inside the removed workspace
# ===========================================================================


class TestRemoveReturnPath:
    """`camp remove` mirrors `camp new`'s stdout contract so the shellenv
    `camp()` wrapper can `cd "$(camp rm)"`: at most one stdout line — the first
    member's repo_root — emitted only on full success from inside the removed
    workspace. Everything else goes to stderr."""

    def _patch_ok_break(self, monkeypatch):

        def fake_break(group, slug, *, env=None, force=False):
            return {"status": "ok", "slug": slug, "removed": ["repo_a", "repo_b"], "errors": []}

        _stub_reconcile_break(monkeypatch, fake_break)

    def _ws_dir(self, g, slug="feat-x"):
        from camp.group.manifest import workspace_dir

        ws = workspace_dir("removegroup", slug, env=g["env"])
        ws.mkdir(parents=True, exist_ok=True)
        return ws

    @pytest.mark.needs_process_table
    def test_outside_workspace_stdout_is_empty(self, inproc_group, monkeypatch, capsys):
        """Removal from OUTSIDE the workspace prints no stdout path — the
        wrapper must not teleport a shell that was never inside it."""
        self._patch_ok_break(monkeypatch)
        cli = _load_cli_module()
        g = inproc_group

        monkeypatch.chdir(g["tmp_path"])
        cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)
        captured = capsys.readouterr()
        assert captured.out == "", "no return path when cwd was outside the workspace"
        assert "removed worktree 'feat-x'" in captured.err

    @pytest.mark.needs_process_table
    def test_inside_workspace_stdout_is_first_member_repo_root(
        self, inproc_group, monkeypatch, capsys
    ):
        """Removal from INSIDE the workspace prints exactly one stdout line:
        the group's first-member repo_root."""
        self._patch_ok_break(monkeypatch)
        cli = _load_cli_module()
        g = inproc_group

        monkeypatch.chdir(self._ws_dir(g))
        cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)
        captured = capsys.readouterr()
        assert captured.out == f"{g['repo_a']}\n", (
            "stdout must be exactly the first member's repo_root, one line"
        )

    @pytest.mark.needs_process_table
    def test_inside_workspace_subdir_also_emits_path(self, inproc_group, monkeypatch, capsys):
        """A cwd deeper inside the workspace (a member worktree subdir) still
        counts as inside."""
        self._patch_ok_break(monkeypatch)
        cli = _load_cli_module()
        g = inproc_group

        sub = self._ws_dir(g) / "repo_a" / "src"
        sub.mkdir(parents=True)
        monkeypatch.chdir(sub)
        cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)
        captured = capsys.readouterr()
        assert captured.out == f"{g['repo_a']}\n"

    @pytest.mark.needs_process_table
    def test_marker_set_suppresses_shellenv_tip(self, inproc_group, monkeypatch, capsys):
        """With the wrapper active (CAMP_SHELL_INTEGRATION set) no tip is
        printed; without it, the nudge names `trailhead shellenv`."""
        self._patch_ok_break(monkeypatch)
        cli = _load_cli_module()
        g = inproc_group

        monkeypatch.chdir(self._ws_dir(g))
        monkeypatch.setenv("CAMP_SHELL_INTEGRATION", "1")
        cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)
        captured = capsys.readouterr()
        assert "shellenv" not in captured.err
        assert captured.out == f"{g['repo_a']}\n"

    @pytest.mark.needs_process_table
    def test_no_marker_prints_shellenv_tip(self, inproc_group, monkeypatch, capsys):
        self._patch_ok_break(monkeypatch)
        cli = _load_cli_module()
        g = inproc_group

        monkeypatch.chdir(self._ws_dir(g))
        monkeypatch.delenv("CAMP_SHELL_INTEGRATION", raising=False)
        cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)
        captured = capsys.readouterr()
        assert "trailhead shellenv" in captured.err

    @pytest.mark.needs_process_table
    def test_new_and_remove_differ_on_the_nudge_under_the_same_env(
        self, inproc_group, monkeypatch, capsys
    ):
        """The wrapper's `new` arm is gone; its `remove` arm isn't. Run both
        commands with the exact same (marker-absent) environment and confirm
        they diverge: `new` stays quiet, `remove` still nudges."""
        import camp.cli.group as group_cli

        self._patch_ok_break(monkeypatch)
        cli = _load_cli_module()
        g = inproc_group
        monkeypatch.delenv("CAMP_SHELL_INTEGRATION", raising=False)

        group_cli._cmd_new_group_cli(
            ["feat-new", "--no-session"], g["group"], g["env"], dry_run=False
        )
        new_err = capsys.readouterr().err

        monkeypatch.chdir(self._ws_dir(g))
        cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)
        remove_err = capsys.readouterr().err

        assert "shellenv" not in new_err
        assert "trailhead shellenv" in remove_err

    def test_failed_removal_from_inside_emits_no_path(self, inproc_group, monkeypatch, capsys):
        """On failure the workspace may still exist — stdout must stay EMPTY so
        the wrapper leaves the shell where it is."""

        cli = _load_cli_module()
        g = inproc_group

        def fake_break(group, slug, *, env=None, force=False):
            return {"status": "ok_with_errors", "slug": slug, "removed": [], "errors": ["boom"]}

        _stub_reconcile_break(monkeypatch, fake_break)
        monkeypatch.chdir(self._ws_dir(g))
        with pytest.raises(SystemExit):
            cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)
        captured = capsys.readouterr()
        assert captured.out == "", "failed removal must not emit a return path"


# ===========================================================================
# Adversarial confinement: symlink-escape paths raise ConfinementError
# ===========================================================================


class TestConfinementAdversarial:
    """The two ConfinementError paths in reconcile_break are each hit by a
    genuinely hostile symlink that makes a path resolve outside the confinement
    root.  These are the paths the LegacyLayoutError test cannot exercise:
    - Path A: a member worktree_path that is a symlink escaping the workspace dir
      (ConfinementError in the member-loop pre-check, before any removal).
    - Path B: the workspace dir itself resolves outside the worktrees root
      (ConfinementError in the pre-rmtree re-check, after all member removals).
    In both cases the target outside the confinement root must survive undeleted.
    """

    def test_member_symlink_escape_raises_confinement_error(self, inproc_group):
        """A manifest whose member worktree_path is a symlink that resolves
        outside the workspace dir triggers ConfinementError BEFORE any removal
        — the symlink target outside the state dir is not touched."""
        from camp.group.manifest import manifest_path_for, write_central_manifest, workspace_dir
        from camp.provision.reconcile import ConfinementError, reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-symlink")

        ws_dir = workspace_dir("removegroup", "feat-symlink", env=g["env"])
        mpath = manifest_path_for("removegroup", "feat-symlink", env=g["env"])

        # Adversarial target lives outside the state dir — must NOT be deleted.
        outside_target = g["tmp_path"] / "adversarial-target"
        outside_target.mkdir()
        sentinel = outside_target / "keep.txt"
        sentinel.write_text("must survive\n")

        # Plant a symlink INSIDE the workspace dir that points to the outside target.
        evil_link = ws_dir / "evil-worktree-link"
        evil_link.symlink_to(outside_target)
        assert evil_link.resolve() == outside_target.resolve(), "symlink setup sanity"
        assert evil_link.resolve() != ws_dir.resolve(), "symlink escapes ws_dir"

        # Overwrite one member entry to use the symlink path as worktree_path.
        data = json.loads(mpath.read_text())
        data["members"][0]["worktree_path"] = str(evil_link)
        write_central_manifest(mpath, data)

        # reconcile_break must detect the escape and raise ConfinementError.
        # It must NOT proceed to remove anything outside the state dir.
        with pytest.raises(ConfinementError):
            reconcile_break(g["group"], "feat-symlink", env=g["env"])

        # The adversarial target must be completely untouched.
        assert sentinel.exists(), (
            "confinement guard must not touch the symlink target outside the state dir"
        )
        assert outside_target.is_dir(), (
            "the outside-target directory must survive after ConfinementError"
        )

    def test_confinement_precedes_dirty_check_git_exec(self, inproc_group, monkeypatch):
        """The confinement pre-check must run BEFORE the dirty-check, so a
        worktree_path that escapes the workspace never gets a `git -C <path>`
        executed in it. Plant an escaping symlink as a member worktree_path, spy
        on _git_is_dirty, and assert ConfinementError is raised WITHOUT it firing
        (force defaults False, so the dirty-check would otherwise run)."""
        import camp.provision.reconcile as reconcile
        from camp.group.manifest import manifest_path_for, write_central_manifest, workspace_dir
        from camp.provision.reconcile import ConfinementError, reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-order")

        ws_dir = workspace_dir("removegroup", "feat-order", env=g["env"])
        mpath = manifest_path_for("removegroup", "feat-order", env=g["env"])

        outside_target = g["tmp_path"] / "order-target"
        outside_target.mkdir()
        evil_link = ws_dir / "evil-order-link"
        evil_link.symlink_to(outside_target)

        data = json.loads(mpath.read_text())
        data["members"][0]["worktree_path"] = str(evil_link)
        write_central_manifest(mpath, data)

        dirty_calls: list = []
        orig = reconcile._git_is_dirty
        monkeypatch.setattr(
            reconcile, "_git_is_dirty", lambda p: dirty_calls.append(p) or orig(p)
        )

        with pytest.raises(ConfinementError):
            reconcile_break(g["group"], "feat-order", env=g["env"])  # force=False

        assert dirty_calls == [], (
            "confinement must gate the dirty-check — no `git -C` may run in an "
            "unconfined worktree_path"
        )

    def test_workspace_dir_resolved_outside_root_refused_before_rmtree(
        self, inproc_group, monkeypatch
    ):
        """When the workspace dir itself resolves outside the worktrees root
        (e.g. via a symlink), reconcile_break raises ConfinementError at the
        pre-rmtree re-check — after member removals succeed but before shutil.rmtree
        — and the outside dir is NOT deleted (ConfinementError is the last guard).

        Setup: monkeypatch reconcile.workspace_dir to return an outside path;
        write member worktree_paths as nonexistent dirs under that outside path
        (wt_path.is_dir() == False → idempotent no-op, no errors, removals 'succeed');
        the pre-rmtree guard then sees the outside dir is not under worktrees_root.
        """
        import camp.provision.reconcile as reconcile
        from camp.group.manifest import manifest_path_for, write_central_manifest
        from camp.provision.reconcile import ConfinementError, reconcile_break

        g = inproc_group
        _provision_inproc(g, "feat-ws-escape")

        mpath = manifest_path_for("removegroup", "feat-ws-escape", env=g["env"])

        # Outside dir: not under the camp state worktrees root.
        outside = g["tmp_path"] / "outside-ws"
        outside.mkdir()
        sentinel = outside / "keep.txt"
        sentinel.write_text("must survive\n")

        # Rewrite manifest members to point to nonexistent paths under `outside`
        # (wt_path.is_dir() == False in _remove_worktree_for_member → no-op,
        # member is counted as 'removed' with no error).
        data = json.loads(mpath.read_text())
        for entry in data["members"]:
            entry["worktree_path"] = str(outside / entry["name"])
        write_central_manifest(mpath, data)

        # Patch reconcile.workspace_dir so ws_dir returns the outside path.
        # This makes ws_resolved resolve outside the real worktrees_root, which
        # triggers ConfinementError at the pre-rmtree re-check.
        real_workspace_dir = reconcile.workspace_dir

        def fake_workspace_dir(group_name, slug, *, env=None):
            if slug == "feat-ws-escape":
                return outside
            return real_workspace_dir(group_name, slug, env=env)

        monkeypatch.setattr(reconcile, "workspace_dir", fake_workspace_dir)

        # reconcile_break reaches the pre-rmtree re-check and raises.
        with pytest.raises(ConfinementError):
            reconcile_break(g["group"], "feat-ws-escape", env=g["env"])

        # The outside dir must not be rmtree'd — the guard fired before shutil.rmtree.
        assert sentinel.exists(), (
            "pre-rmtree confinement guard must not delete the outside dir"
        )
        assert outside.is_dir(), (
            "the outside workspace dir must survive after ConfinementError"
        )


# ===========================================================================
# The derived session teardown guard, end to end through the real CLI
# ===========================================================================


_GUARD_UUID = "cccccccc-3333-4333-8333-333333333333"
_GUARD_UUID_B = "dddddddd-4444-4444-8444-444444444444"


@pytest.fixture()
def reaper():
    """Tracks every process a test spawns and kills what is left on the way out."""
    spawned: list[subprocess.Popen] = []
    yield spawned
    for p in spawned:
        for target in (lambda: os.killpg(p.pid, signal.SIGKILL), p.kill):
            try:
                target()
            except OSError:
                pass
        p.wait()
        if p.stdin:
            p.stdin.close()


# Idle stand-ins are copies of sh blocked reading a pipe nobody writes: a
# multi-call coreutils (uutils) picks its applet from argv[0] and will not run
# a copy of sleep under another name.
_IDLE = ("-c", "read _")


def _copy_of(tool: str, name: str, tmp_path: Path) -> Path:
    """A copy of *tool* named *name*, so its argv[0] and command name are *name*."""
    bin_dir = tmp_path / "standins"
    bin_dir.mkdir(exist_ok=True)
    target = bin_dir / name
    if not target.exists():
        copy_executable(shutil.which(tool), target)
    return target


def _spawn(reaper, argv, *, cwd, executable=None):
    p = subprocess.Popen(
        argv,
        cwd=str(cwd),
        executable=executable,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    reaper.append(p)
    return p


def _wait_for(predicate, what: str, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = predicate()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


def _child_pid(parent_pid: int, comm: str) -> int:
    from camp.launch.workspace_processes import read_table

    return _wait_for(
        lambda: next(
            (p.pid for p in read_table() if p.ppid == parent_pid and p.comm == comm), None
        ),
        f"a {comm!r} child of {parent_pid}",
    )


def _alive(pid: int) -> bool:
    from camp.launch.workspace_processes import read_table

    return any(p.pid == pid for p in read_table())


def _is_gone(pid: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.02)
    return False


def _conversation(remove_env, reaper, *, cwd: Path | None = None, in_tmux: bool = True) -> int:
    """A running conversation stand-in: a copy of sh named `claude` idling on read, started
    under a copy of sh presenting itself as the tmux server when *in_tmux*.
    Returns the claude pid."""
    tmp_path = remove_env["tmp_path"]
    cwd = cwd or remove_env["ws_dir"]
    claude = _copy_of("sh", "claude", tmp_path)
    if not in_tmux:
        return _spawn(reaper, [str(claude), *_IDLE], cwd=cwd).pid
    fake_tmux = _copy_of("sh", "tmux", tmp_path)
    server = _spawn(
        reaper,
        ["tmux: server", "-c", f'exec 3<&0; "{claude}" -c "read _" <&3 & wait'],
        cwd=cwd,
        executable=str(fake_tmux),
    )
    return _child_pid(server.pid, "claude")


class TestCampRemoveSessionGuard:
    """`camp rm` refuses only when a Claude conversation is running, in tmux or
    not, rooted in the workspace; a parked transcript never blocks. Derived from the
    process table each time, never stored."""

    def _seed_transcript(self, remove_env, session_id, cwd: Path):
        projects = Path(remove_env["env"]["TRAILHEAD_CLAUDE_DIR"]) / "projects"
        directory = projects / str(cwd).replace("/", "-").replace(".", "-")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{session_id}.jsonl"
        path.write_text(json.dumps({"type": "user", "cwd": str(cwd)}) + "\n", encoding="utf-8")
        return path

    @pytest.mark.needs_process_table
    def test_a_parked_session_alone_does_not_block_and_removal_says_it_discards_it(
        self, remove_env
    ):
        self._seed_transcript(remove_env, _GUARD_UUID, remove_env["ws_dir"])
        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, f"a parked session must not block removal: {r.stderr}"
        assert "1 parked conversation" in r.stderr, r.stderr
        assert not _manifest_path(remove_env).exists()
        assert not remove_env["ws_dir"].exists()

    @pytest.mark.needs_process_table
    def test_the_parked_count_covers_every_parked_conversation(self, remove_env):
        self._seed_transcript(remove_env, _GUARD_UUID, remove_env["ws_dir"])
        self._seed_transcript(remove_env, _GUARD_UUID_B, remove_env["ws_dir"] / "repo_a")
        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, r.stderr
        assert "2 parked conversations" in r.stderr, r.stderr

    @pytest.mark.needs_process_table
    def test_a_parked_session_elsewhere_is_not_counted(self, remove_env, tmp_path):
        self._seed_transcript(remove_env, _GUARD_UUID, tmp_path / "elsewhere")
        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, r.stderr
        assert "parked" not in r.stderr, r.stderr

    @pytest.mark.needs_process_table
    def test_a_harness_listing_camp_cannot_read_no_longer_blocks_removal(self, remove_env):
        remove_env["agents_file"].write_text("not json at all", encoding="utf-8")
        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")
        assert r.returncode == 0, r.stderr
        assert not _manifest_path(remove_env).exists()

    @pytest.mark.needs_process_table
    def test_a_running_conversation_in_tmux_rooted_in_the_workspace_is_refused(
        self, remove_env, reaper
    ):
        claude_pid = _conversation(remove_env, reaper)

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert r.returncode != 0, f"a running conversation must block removal: {r.stderr}"
        assert f"pid {claude_pid}" in r.stderr, r.stderr
        assert "claude" in r.stderr, r.stderr
        assert str(remove_env["ws_dir"]) in r.stderr, r.stderr
        assert "--force" in r.stderr, r.stderr
        assert r.stdout == "", "a refused removal must print no return path"

    @pytest.mark.needs_process_table
    def test_a_refused_removal_tears_down_nothing_and_kills_nothing(self, remove_env, reaper):
        claude_pid = _conversation(remove_env, reaper)
        leaked = _spawn(
            reaper, [str(_copy_of("sh", "leaky", remove_env["tmp_path"])), *_IDLE],
            cwd=remove_env["ws_dir"],
        )

        _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert _manifest_path(remove_env).is_file(), "the guard must fire before teardown"
        assert remove_env["ws_dir"].is_dir()
        assert _alive(claude_pid)
        assert leaked.poll() is None, "a refused removal must not kill the leaked process"

    @pytest.mark.needs_process_table
    def test_a_refused_dry_run_promises_nothing(self, remove_env, reaper):
        """A dry run that would be refused must say so, not promise a removal
        that would actually be blocked."""
        claude_pid = _conversation(remove_env, reaper)
        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup", "--dry-run")
        assert r.returncode != 0, r.stderr
        assert "would remove" not in r.stderr, r.stderr
        assert f"pid {claude_pid}" in r.stderr, r.stderr
        assert _manifest_path(remove_env).is_file()

    @pytest.mark.needs_process_table
    def test_a_conversation_rooted_in_another_workspace_does_not_block(
        self, remove_env, reaper
    ):
        other = remove_env["tmp_path"] / "somewhere-else"
        other.mkdir()
        claude_pid = _conversation(remove_env, reaper, cwd=other)

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert _alive(claude_pid), "a conversation outside the workspace must be left alone"

    @pytest.mark.needs_process_table
    def test_a_claude_process_outside_tmux_blocks_and_survives(self, remove_env, reaper):
        claude_pid = _conversation(remove_env, reaper, in_tmux=False)

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert r.returncode != 0, r.stderr
        assert f"pid {claude_pid}" in r.stderr and "--force" in r.stderr, r.stderr
        assert _alive(claude_pid), "a refused removal kills nothing"
        assert remove_env["ws_dir"].is_dir()

    @pytest.mark.needs_process_table
    def test_a_claude_that_is_the_caller_does_not_block_its_own_removal(self, remove_env):
        """camp rm run by a Claude session on its own workspace: that session
        is the caller (or the caller's ancestor), ending the work deliberately."""
        claude_sh = _copy_of("sh", "claude", remove_env["tmp_path"])

        r = subprocess.run(
            [
                str(claude_sh), "-c", '"$0" "$@"; exit $?',
                sys.executable, str(_CLI_CAMP), "rm", "ws-slug", "--group", "rmgroup",
            ],
            capture_output=True,
            text=True,
            env=remove_env["env"],
            cwd=remove_env["ws_dir"],
        )

        assert r.returncode == 0, r.stderr
        assert not remove_env["ws_dir"].exists()

    @pytest.mark.needs_process_table
    def test_force_kills_a_claude_process_outside_tmux(self, remove_env, reaper):
        claude_pid = _conversation(remove_env, reaper, in_tmux=False)

        r = _camp(remove_env, "rm", "--force", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert not remove_env["ws_dir"].exists()
        assert _is_gone(claude_pid)

    @pytest.mark.needs_process_table
    def test_force_kills_a_running_conversation_and_removes_the_workspace(
        self, remove_env, reaper
    ):
        self._seed_transcript(remove_env, _GUARD_UUID, remove_env["ws_dir"])
        claude_pid = _conversation(remove_env, reaper)

        r = _camp(remove_env, "rm", "--force", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, f"--force must skip the session guard: {r.stderr}"
        assert not _manifest_path(remove_env).exists()
        assert not remove_env["ws_dir"].exists()
        assert _is_gone(claude_pid), "--force kills the running conversation"

    @pytest.mark.needs_process_table
    def test_the_guard_writes_nothing(self, remove_env, reaper):
        """`camp rm` is not among the flows the statelessness guard enumerates,
        and this guard must not make it need to be."""
        _conversation(remove_env, reaper)
        first = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")
        assert first.returncode != 0
        before = _state_tree(remove_env["state_dir"])
        second = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")
        assert second.returncode != 0
        assert _state_tree(remove_env["state_dir"]) == before, (
            "a derived guard accumulates nothing across refusals"
        )


class TestCampRemoveRefusesAConversationItCannotLocate:
    def _table(self, monkeypatch, *, cwd):
        import camp.launch.workspace_processes as wp

        proc = lambda pid, ppid, argv, cwd=None: wp.Proc(  # noqa: E731
            pid=pid, ppid=ppid, uid=os.getuid(), started=str(pid),
            comm=Path(argv[0]).name, argv=tuple(argv), cwd=cwd,
        )
        table = [
            proc(1, 0, ["init"]),
            proc(10, 1, ["tmux: server"]),
            proc(20, 10, ["claude"], cwd=cwd),
        ]
        monkeypatch.setattr(wp, "read_table", lambda **kw: table)

    def test_a_claude_in_tmux_with_an_unreadable_cwd_refuses_naming_force(
        self, inproc_group, monkeypatch, capsys
    ):
        g = inproc_group
        _provision_inproc(g, "feat-loc")
        self._table(monkeypatch, cwd=None)

        with pytest.raises(SystemExit) as exc:
            _load_cli_module()._cmd_remove_group_cli(["feat-loc"], g["group"], g["env"], dry_run=False)

        assert exc.value.code != 0
        err = capsys.readouterr().err
        assert "pid 20" in err and "--force" in err
        from camp.group.manifest import workspace_dir

        assert workspace_dir("removegroup", "feat-loc", env=g["env"]).is_dir()

    def test_force_removes_past_it(self, inproc_group, monkeypatch):
        g = inproc_group
        _provision_inproc(g, "feat-loc")
        self._table(monkeypatch, cwd=None)

        _load_cli_module()._cmd_remove_group_cli(["--force", "feat-loc"], g["group"], g["env"], dry_run=False)

    def test_a_claude_in_tmux_with_a_readable_cwd_elsewhere_does_not_block(
        self, inproc_group, monkeypatch
    ):
        g = inproc_group
        _provision_inproc(g, "feat-loc")
        self._table(monkeypatch, cwd=Path("/elsewhere"))

        _load_cli_module()._cmd_remove_group_cli(["feat-loc"], g["group"], g["env"], dry_run=False)


class TestCampRemoveFailsClosedOnAnUnreadableProcessTable:
    @pytest.fixture()
    def unreadable(self, monkeypatch):
        import camp.launch.workspace_processes as wp

        def refuse(**kwargs):
            raise wp.ProcessTableUnreadable("no /proc here")

        monkeypatch.setattr(wp, "read_table", refuse)

    def test_removal_is_refused_naming_force(self, inproc_group, unreadable, capsys):
        cli = _load_cli_module()
        g = inproc_group

        with pytest.raises(SystemExit) as exc:
            cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=False)

        assert exc.value.code != 0
        err = capsys.readouterr().err
        assert "--force" in err
        assert "no /proc here" in err

    def test_a_dry_run_reports_the_refusal(self, inproc_group, unreadable, capsys):
        cli = _load_cli_module()
        g = inproc_group

        with pytest.raises(SystemExit) as exc:
            cli._cmd_remove_group_cli(["feat-x"], g["group"], g["env"], dry_run=True)

        assert exc.value.code != 0
        assert "--force" in capsys.readouterr().err

    def test_force_proceeds_and_says_it_could_not_look_for_leaked_processes(
        self, inproc_group, unreadable, monkeypatch, capsys
    ):

        _stub_reconcile_break(
            monkeypatch,
            lambda group, slug, *, env=None, force=False: {
                "status": "ok", "slug": slug, "removed": ["repo_a"], "errors": [],
            },
        )
        cli = _load_cli_module()
        g = inproc_group

        cli._cmd_remove_group_cli(["--force", "feat-x"], g["group"], g["env"], dry_run=False)

        err = capsys.readouterr().err
        assert "removed worktree 'feat-x'" in err
        assert "no /proc here" in err


class TestCampRemoveReapsWhatIsStillRootedInTheWorkspace:
    def _leaker(self, remove_env, reaper, name="leaky", cwd=None):
        return _spawn(
            reaper,
            [str(_copy_of("sh", name, remove_env["tmp_path"])), *_IDLE],
            cwd=cwd or remove_env["ws_dir"],
        )

    @pytest.mark.needs_process_table
    def test_a_leaked_process_with_its_cwd_in_the_workspace_is_gone_after_removal(
        self, remove_env, reaper
    ):
        leaked = self._leaker(remove_env, reaper, cwd=remove_env["ws_dir"] / "repo_a")

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert leaked.wait(timeout=10) == -signal.SIGTERM
        assert not remove_env["ws_dir"].exists()

    @pytest.mark.needs_process_table
    def test_a_process_with_an_argument_in_the_workspace_is_gone_after_removal(
        self, remove_env, reaper
    ):
        leaked = _spawn(
            reaper,
            [sys.executable, "-c", "import time; time.sleep(300)", str(remove_env["ws_dir"] / "x.log")],
            cwd=remove_env["tmp_path"],
        )

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert leaked.wait(timeout=10) == -signal.SIGTERM

    @pytest.mark.needs_process_table
    def test_a_process_that_ignores_sigterm_is_killed(self, remove_env, reaper):
        leaked = _spawn(
            reaper,
            [
                sys.executable, "-c",
                "import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);"
                "open('ready','w').close();time.sleep(300)",
            ],
            cwd=remove_env["ws_dir"],
        )
        _wait_for((remove_env["ws_dir"] / "ready").exists, "the process to ignore SIGTERM")

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert leaked.wait(timeout=10) == -signal.SIGKILL

    @pytest.mark.needs_process_table
    def test_a_process_of_another_workspace_is_left_alone(self, remove_env, reaper):
        bystander = self._leaker(remove_env, reaper, cwd=remove_env["tmp_path"])

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert bystander.poll() is None

    @pytest.mark.needs_process_table
    def test_the_callers_own_shell_inside_the_workspace_survives(self, remove_env, reaper):
        marker = remove_env["tmp_path"] / "shell-finished"
        script = (
            f'"{sys.executable}" "{_CLI_CAMP}" rm ws-slug --group rmgroup >/dev/null 2>&1; '
            f'echo "$?" > "{marker}"'
        )
        shell = subprocess.Popen(
            ["sh", "-c", script],
            cwd=str(remove_env["ws_dir"]),
            env=remove_env["env"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        reaper.append(shell)

        shell.wait(timeout=60)

        assert marker.read_text().strip() == "0", "camp rm must exit cleanly inside its own shell"
        assert shell.returncode == 0, "the invoking shell must not have been signalled"
        assert not remove_env["ws_dir"].exists()

    @pytest.mark.needs_process_table
    def test_a_dry_run_kills_nothing_and_names_what_it_would_kill(self, remove_env, reaper):
        leaked = self._leaker(remove_env, reaper)

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup", "--dry-run")

        assert r.returncode == 0, r.stderr
        assert f"would kill pid {leaked.pid} (leaky)" in r.stderr, r.stderr
        assert "300" not in r.stderr.split("would kill", 1)[1].splitlines()[0], (
            "a dry run names the command, never its arguments"
        )
        assert leaked.poll() is None, "a dry run kills nothing"
        assert _manifest_path(remove_env).is_file()
        assert remove_env["ws_dir"].is_dir()


class _FakeTmux:
    """A tmux holding (or not) the workspace's session, answering from a script."""

    def __init__(self, ws_dir: Path, *, initial=True, after_kill=False, pane_pids=(), on_kill=None):
        self._ws_dir = ws_dir
        self._initial = initial
        self._after_kill = after_kill
        self._pane_pids = list(pane_pids)
        self._on_kill = on_kill
        self.killed: list[str] = []
        self.workspace_present_at_kill: list[bool] = []

    def pane_pids(self, name):
        return list(self._pane_pids)

    def has_session(self, name):
        return self._after_kill if self.killed else self._initial

    def list_windows(self, name):
        from camp.launch.tmux import WindowListing

        return WindowListing(windows=())

    def kill_session(self, name):
        self.killed.append(name)
        self.workspace_present_at_kill.append(self._ws_dir.is_dir())
        if self._on_kill:
            self._on_kill()


class TestCampRemoveFromInsideTheWorkspacesOwnSession:
    """Stopping the session kills the caller, so it comes last."""

    @pytest.fixture()
    def provisioned(self, inproc_group):
        from camp.group.manifest import workspace_dir

        g = inproc_group
        _provision_inproc(g, "feat-in")
        g["ws_dir"] = workspace_dir("removegroup", "feat-in", env=g["env"])
        return g

    def _install(self, monkeypatch, g, *, inside, on_kill=None):
        import camp.launch.stop_workspace as stop_engine
        import camp.launch.tmux as tmux_mod

        fake = _FakeTmux(
            g["ws_dir"], initial=True, after_kill=False,
            pane_pids=[os.getpid()] if inside else [], on_kill=on_kill,
        )
        monkeypatch.setattr(tmux_mod, "Tmux", lambda *a, **kw: fake)
        engine_calls = []
        real = stop_engine.stop_workspace
        monkeypatch.setattr(
            stop_engine,
            "stop_workspace",
            lambda *a, **kw: engine_calls.append(a) or real(*a, **{**kw, "poll_timeout": 0.2, "poll_interval": 0.01}),
        )
        monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1,0")
        return fake, engine_calls

    @pytest.mark.needs_process_table
    def test_the_session_is_stopped_after_the_worktrees_are_gone_and_the_return_path_printed(
        self, provisioned, monkeypatch, capsys
    ):
        g = provisioned
        seen = {}

        def at_kill():
            seen["stdout"] = capsys.readouterr().out

        fake, engine_calls = self._install(monkeypatch, g, inside=True, on_kill=at_kill)
        monkeypatch.chdir(g["ws_dir"])

        _load_cli_module()._cmd_remove_group_cli(["feat-in"], g["group"], g["env"], dry_run=False)

        assert len(fake.killed) == 1
        assert fake.workspace_present_at_kill == [False], "the workspace is gone before the stop"
        assert seen["stdout"].strip() == str(g["group"]["members"][0]["repo_root"])
        assert engine_calls == [], "the stop engine would reconcile a record in a deleted workspace"

    @pytest.mark.needs_process_table
    def test_a_caller_outside_the_session_stops_it_first(self, provisioned, monkeypatch):
        g = provisioned
        fake, engine_calls = self._install(monkeypatch, g, inside=False)

        _load_cli_module()._cmd_remove_group_cli(["feat-in"], g["group"], g["env"], dry_run=False)

        assert fake.workspace_present_at_kill == [True]
        assert len(engine_calls) == 1

    @pytest.mark.needs_process_table
    def test_a_caller_with_no_tmux_environment_is_not_taken_to_be_inside(
        self, provisioned, monkeypatch
    ):
        g = provisioned
        fake, engine_calls = self._install(monkeypatch, g, inside=True)
        monkeypatch.delenv("TMUX")

        _load_cli_module()._cmd_remove_group_cli(["feat-in"], g["group"], g["env"], dry_run=False)

        assert fake.workspace_present_at_kill == [True]
        assert len(engine_calls) == 1

    def test_a_failed_removal_from_inside_leaves_the_session_standing(
        self, provisioned, monkeypatch
    ):
        import camp.provision.reconcile as reconcile

        g = provisioned
        fake, _ = self._install(monkeypatch, g, inside=True)
        monkeypatch.setattr(
            reconcile, "reconcile_break",
            lambda *a, **kw: {"status": "ok_with_errors", "removed": [], "errors": ["x: boom"]},
        )

        with pytest.raises(SystemExit):
            _load_cli_module()._cmd_remove_group_cli(["feat-in"], g["group"], g["env"], dry_run=False)

        assert fake.killed == []


class TestCampRemoveStopsTheWorkspaceSession:
    @pytest.fixture()
    def provisioned(self, inproc_group):
        from camp.group.manifest import workspace_dir

        g = inproc_group
        _provision_inproc(g, "feat-stop")
        g["ws_dir"] = workspace_dir("removegroup", "feat-stop", env=g["env"])
        return g

    def _tmux(self, monkeypatch, g, **kwargs):
        import camp.launch.stop_workspace as stop_engine
        import camp.launch.tmux as tmux_mod

        fake = _FakeTmux(g["ws_dir"], **kwargs)
        monkeypatch.setattr(tmux_mod, "Tmux", lambda *a, **kw: fake)
        real = stop_engine.stop_workspace
        monkeypatch.setattr(
            stop_engine,
            "stop_workspace",
            lambda *a, **kw: real(*a, **{**kw, "poll_timeout": 0.2, "poll_interval": 0.01}),
        )
        return fake

    @pytest.mark.needs_process_table
    def test_the_session_is_stopped_before_the_worktrees_are_deleted(
        self, provisioned, monkeypatch, capsys
    ):
        from camp.launch.naming import workspace_session_name

        g = provisioned
        tmux = self._tmux(monkeypatch, g, after_kill=False)

        _load_cli_module()._cmd_remove_group_cli(["feat-stop"], g["group"], g["env"], dry_run=False)

        assert tmux.killed == [workspace_session_name("removegroup", "feat-stop")]
        assert tmux.workspace_present_at_kill == [True]
        assert not g["ws_dir"].exists()
        assert "removed worktree 'feat-stop'" in capsys.readouterr().err

    @pytest.mark.needs_process_table
    def test_no_session_means_nothing_to_stop_and_the_removal_proceeds(
        self, provisioned, monkeypatch
    ):
        g = provisioned
        tmux = self._tmux(monkeypatch, g, initial=False)

        _load_cli_module()._cmd_remove_group_cli(["feat-stop"], g["group"], g["env"], dry_run=False)

        assert tmux.killed == []
        assert not g["ws_dir"].exists()

    @pytest.mark.needs_process_table
    @pytest.mark.parametrize(
        ("scenario", "words"),
        [
            ({"initial": None}, "did not answer"),
            ({"after_kill": True}, "still present"),
        ],
        ids=["tmux-unanswered", "session-still-present"],
    )
    def test_a_stop_that_did_not_succeed_refuses_the_removal_naming_force(
        self, provisioned, monkeypatch, capsys, scenario, words
    ):
        g = provisioned
        self._tmux(monkeypatch, g, **scenario)

        with pytest.raises(SystemExit) as exc:
            _load_cli_module()._cmd_remove_group_cli(
                ["feat-stop"], g["group"], g["env"], dry_run=False
            )

        assert exc.value.code != 0
        err = capsys.readouterr().err
        assert words in err and "--force" in err
        assert g["ws_dir"].is_dir(), "a refused removal deletes nothing"

    @pytest.mark.parametrize(
        "scenario",
        [{"initial": None}, {"after_kill": True}],
        ids=["tmux-unanswered", "session-still-present"],
    )
    def test_force_carries_on_past_a_stop_that_did_not_succeed(
        self, provisioned, monkeypatch, scenario
    ):
        g = provisioned
        self._tmux(monkeypatch, g, **scenario)

        _load_cli_module()._cmd_remove_group_cli(
            ["--force", "feat-stop"], g["group"], g["env"], dry_run=False
        )

        assert not g["ws_dir"].exists()

    @pytest.mark.needs_process_table
    def test_a_dry_run_names_the_session_it_would_stop_and_stops_nothing(
        self, provisioned, monkeypatch, capsys
    ):
        from camp.launch.naming import workspace_session_name

        g = provisioned
        tmux = self._tmux(monkeypatch, g)

        _load_cli_module()._cmd_remove_group_cli(["feat-stop"], g["group"], g["env"], dry_run=True)

        err = capsys.readouterr().err
        session = workspace_session_name("removegroup", "feat-stop")
        assert f"would stop tmux session {session}" in err
        assert tmux.killed == []
        assert g["ws_dir"].is_dir()


def _state_tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# ---------------------------------------------------------------------------
# AC32: `camp remove` never reads the workspace's window record — it tears
# down manifest.json and the worktrees via reconcile_break, and windows.json
# (a sibling of manifest.json under the same ws_dir) is removed along with
# everything else in the directory, never inspected first.
# ---------------------------------------------------------------------------


class TestCampRemoveRefusesBeforeTearingAnythingDown:
    """Every refusal reconcile_break could make is made before the session is
    stopped or a process is killed."""

    def _leaker(self, remove_env, reaper, cwd):
        return _spawn(
            reaper, [str(_copy_of("sh", "leaky", remove_env["tmp_path"])), *_IDLE], cwd=cwd
        )

    def test_a_workspace_dir_symlinked_outside_the_worktrees_root_is_refused_with_nothing_killed(
        self, remove_env, reaper
    ):
        ws_dir = remove_env["ws_dir"]
        outside = remove_env["tmp_path"] / "outside-the-root"
        outside.mkdir()
        moved = outside / "ws-slug"
        ws_dir.rename(moved)
        ws_dir.symlink_to(moved)
        leaked = self._leaker(remove_env, reaper, moved)

        r = _camp(remove_env, "rm", "--force", "ws-slug", "--group", "rmgroup")

        assert r.returncode != 0, r.stderr
        assert "outside the worktrees" in r.stderr, r.stderr
        assert leaked.poll() is None, "a refused removal kills nothing"
        assert moved.is_dir()

    def test_a_member_worktree_path_outside_the_workspace_is_refused_with_nothing_killed(
        self, remove_env, reaper
    ):
        manifest = _manifest_path(remove_env)
        data = json.loads(manifest.read_text())
        elsewhere = remove_env["tmp_path"] / "elsewhere"
        elsewhere.mkdir()
        data["members"][0]["worktree_path"] = str(elsewhere)
        manifest.write_text(json.dumps(data))
        leaked = self._leaker(remove_env, reaper, remove_env["ws_dir"])

        r = _camp(remove_env, "rm", "--force", "ws-slug", "--group", "rmgroup")

        assert r.returncode != 0, r.stderr
        assert "resolves outside" in r.stderr, r.stderr
        assert leaked.poll() is None, "a refused removal kills nothing"
        assert remove_env["ws_dir"].is_dir()

    def test_a_workspace_that_does_not_exist_is_refused_before_anything_is_killed(
        self, remove_env, reaper
    ):
        leaked = self._leaker(remove_env, reaper, remove_env["tmp_path"])

        r = _camp(remove_env, "rm", "no-such-slug", "--group", "rmgroup")

        assert r.returncode != 0, r.stderr
        assert leaked.poll() is None

    def test_a_dirty_refusal_stops_no_session(self, inproc_group, monkeypatch):
        import camp.launch.stop_workspace as stop_engine
        import camp.launch.tmux as tmux_mod
        from camp.group.manifest import workspace_dir

        g = inproc_group
        _provision_inproc(g, "feat-dirty")
        ws_dir = workspace_dir("removegroup", "feat-dirty", env=g["env"])
        (ws_dir / "repo_a" / "dirty.txt").write_text("uncommitted\n")
        fake = _FakeTmux(ws_dir)
        monkeypatch.setattr(tmux_mod, "Tmux", lambda *a, **kw: fake)
        monkeypatch.setattr(
            stop_engine, "stop_workspace", lambda *a, **kw: pytest.fail("a stop was attempted")
        )

        with pytest.raises(SystemExit):
            _load_cli_module()._cmd_remove_group_cli(
                ["feat-dirty"], g["group"], g["env"], dry_run=False
            )

        assert fake.killed == []
        assert ws_dir.is_dir()


class TestCampRemoveReadsATmuxThatCannotBeReached:
    """A tmux that prints a connection error and exits 1 has not said the
    session is absent: only "no server" has."""

    def _tmux_on_path(self, remove_env, stderr_text):
        bin_dir = remove_env["tmp_path"] / "fake-tmux-bin"
        bin_dir.mkdir()
        fake = bin_dir / "tmux"
        fake.write_text(f"#!/bin/sh\necho {stderr_text!r} >&2\nexit 1\n")
        fake.chmod(0o755)
        return {"PATH": f"{bin_dir}{os.pathsep}{remove_env['env'].get('PATH', '')}"}

    @pytest.mark.needs_process_table
    def test_a_connection_refused_by_permission_refuses_the_removal_naming_force(self, remove_env):
        path = self._tmux_on_path(
            remove_env, "error connecting to /tmp/tmux-1000/default (Operation not permitted)"
        )

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup", extra_env=path)

        assert r.returncode != 0, r.stderr
        assert "did not answer" in r.stderr and "--force" in r.stderr, r.stderr
        assert remove_env["ws_dir"].is_dir()

    def test_force_removes_past_a_tmux_that_cannot_be_reached(self, remove_env):
        path = self._tmux_on_path(
            remove_env, "error connecting to /tmp/tmux-1000/default (Operation not permitted)"
        )

        r = _camp(remove_env, "rm", "--force", "ws-slug", "--group", "rmgroup", extra_env=path)

        assert r.returncode == 0, r.stderr
        assert not remove_env["ws_dir"].exists()

    @pytest.mark.needs_process_table
    def test_no_server_running_is_no_session_and_the_removal_proceeds(self, remove_env):
        path = self._tmux_on_path(
            remove_env, "error connecting to /tmp/tmux-1000/default (No such file or directory)"
        )

        r = _camp(remove_env, "rm", "ws-slug", "--group", "rmgroup", extra_env=path)

        assert r.returncode == 0, r.stderr
        assert not remove_env["ws_dir"].exists()


@pytest.mark.needs_process_table
class TestCampRemoveWindowRecordDegradation:
    def test_missing_valid_and_corrupt_records_answer_identically(self, tmp_path: Path, monkeypatch):
        from ._helpers import (
            WINDOW_RECORD_STATES,
            assert_identical_across_record_states,
            seed_window_record,
        )

        results = {}
        for state in WINDOW_RECORD_STATES:
            env_ = _provision_removable_workspace(tmp_path / state, monkeypatch)
            seed_window_record(env_["ws_dir"], state)

            r = _camp(env_, "remove", "ws-slug", "--group", "rmgroup")
            results[state] = (r.returncode, r.stdout, r.stderr)

        assert_identical_across_record_states(results, verb="remove", compare_stderr=True)


def _plant_bad_locks_folder(remove_env) -> Path:
    import shutil

    locks = remove_env["state_dir"] / "rmgroup" / "worktrees" / ".locks"
    shutil.rmtree(locks, ignore_errors=True)
    locks.write_text("not a directory")
    return locks


def _plant_symlinked_slug_lock(remove_env, tmp_path: Path) -> Path:
    locks = remove_env["state_dir"] / "rmgroup" / "worktrees" / ".locks"
    locks.mkdir(exist_ok=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")
    (locks / "ws-slug.lock").unlink(missing_ok=True)
    (locks / "ws-slug.lock").symlink_to(victim)
    return victim


@pytest.mark.needs_process_table
class TestVerbsRefuseBadLockPathsWithOnePrefix:
    @pytest.mark.parametrize(
        ("argv", "prefix", "lines_before"),
        [
            (["activate", "--background", "repo_a", "--name", "ws-slug"],
             "camp activate --background: lock folder ", 0),
            (["setup", "ws-slug"], "camp setup: lock folder ", 0),
            # remove prints its ownership notice first when no host name is declared
            (["remove", "ws-slug"], "camp remove: lock folder ", 1),
            (["new", "another-slug", "--no-session"],
             "camp new: workspace bring-up failed: lock folder ", 0),
        ],
        ids=["activate-background", "setup", "remove", "new"],
    )
    def test_the_refusal_carries_one_camp_prefix(self, remove_env, argv, prefix, lines_before):
        if "--background" in argv:
            (remove_env["config_dir"] / "groups" / "rmgroup.toml").write_text(
                f'''[group]
name = "rmgroup"

[[members]]
name = "repo_a"
repo_root = "{remove_env["repo_a"]}"
tasks = ["hook"]

[tasks.hook]
phase = "activate"
required = true

[[tasks.hook.steps]]
name = "noop"
cmd = ["true"]
'''
            )
        locks = _plant_bad_locks_folder(remove_env)

        r = _camp(remove_env, *argv, "--group", "rmgroup", extra_env={"CAMP_TEST_NO_EXEC": "1"})

        assert r.returncode == 1, r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        lines = r.stderr.strip().splitlines()
        assert len(lines) == lines_before + 1, r.stderr
        refusal = lines[-1]
        assert refusal.startswith(prefix), r.stderr
        assert "camp: " not in refusal[len(prefix):], r.stderr
        assert str(locks) in refusal, r.stderr


class TestActivateRefusesBadLockPaths:
    def test_a_regular_file_where_the_lock_folder_belongs_is_one_clean_line(self, remove_env):
        locks = _plant_bad_locks_folder(remove_env)

        r = _camp(remove_env, "activate", "repo_a", "--name", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 1, r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        assert r.stderr.startswith("camp activate: lock folder "), r.stderr
        assert "camp: " not in r.stderr[len("camp activate: "):], r.stderr
        assert "is a regular file" in r.stderr and str(locks) in r.stderr, r.stderr
        assert len(r.stderr.strip().splitlines()) == 1, r.stderr

    def test_a_symlinked_lock_file_is_one_clean_line_and_its_target_untouched(
        self, remove_env, tmp_path
    ):
        victim = _plant_symlinked_slug_lock(remove_env, tmp_path)

        r = _camp(remove_env, "activate", "repo_a", "--name", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 1, r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        assert r.stderr.startswith("camp activate: "), r.stderr
        assert "is a symlink" in r.stderr, r.stderr
        assert victim.read_text() == "precious"

    def test_a_symlinked_member_guard_lock_is_one_clean_line(self, remove_env, tmp_path):
        group_toml = remove_env["config_dir"] / "groups" / "rmgroup.toml"
        group_toml.write_text(
            f'''[group]
name = "rmgroup"

[[members]]
name = "repo_a"
repo_root = "{remove_env["repo_a"]}"
tasks = ["hook"]

[[members]]
name = "repo_b"
repo_root = "{remove_env["repo_b"]}"

[tasks.hook]
phase = "activate"
required = true

[[tasks.hook.steps]]
name = "noop"
cmd = ["true"]
'''
        )
        locks = remove_env["state_dir"] / "rmgroup" / "worktrees" / ".locks"
        victim = tmp_path / "victim.txt"
        victim.write_text("precious")
        (locks / "ws-slug.repo_a.activate.lock").symlink_to(victim)

        r = _camp(remove_env, "activate", "repo_a", "--name", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 1, r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        assert r.stderr.startswith("camp activate: "), r.stderr
        assert "is a symlink" in r.stderr, r.stderr
        assert victim.read_text() == "precious"


@pytest.mark.needs_process_table
class TestRemoveReapsSymlinkedMemberLocks:
    def test_a_symlinked_member_lock_is_unlinked_as_a_link_and_the_rest_are_cleared(
        self, remove_env, tmp_path
    ):
        locks = remove_env["state_dir"] / "rmgroup" / "worktrees" / ".locks"
        victim = tmp_path / "victim.txt"
        victim.write_text("precious")
        link = locks / "ws-slug.repo_a.activate.lock"
        link.symlink_to(victim)
        regular = locks / "ws-slug.repo_b.activate.lock"
        regular.write_text("")

        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        assert not _manifest_path(remove_env).exists()
        assert not link.is_symlink() and not link.exists()
        assert not regular.exists()
        assert victim.read_text() == "precious"


@pytest.mark.needs_process_table
class TestRemoveSucceedsPastANonRegularMemberLock:
    @pytest.mark.parametrize("plant", ["directory", "fifo", "unopenable"])
    def test_the_teardown_is_reported_as_removed(self, remove_env, plant):
        locks = remove_env["state_dir"] / "rmgroup" / "worktrees" / ".locks"
        planted = locks / "ws-slug.repo_a.activate.lock"
        if plant == "directory":
            planted.mkdir()
            (planted / "keep.txt").write_text("keep")
        elif plant == "unopenable":
            planted.write_text("")
            planted.chmod(0o400)
        else:
            os.mkfifo(planted)
        regular = locks / "ws-slug.repo_b.activate.lock"
        regular.write_text("")

        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        assert "camp remove: removed worktree 'ws-slug'" in r.stderr, r.stderr
        assert not _manifest_path(remove_env).exists()
        assert not regular.exists()
        if plant == "directory":
            assert (planted / "keep.txt").read_text() == "keep"
        elif plant == "unopenable":
            assert planted.is_file()
        else:
            assert not planted.exists() and not planted.is_symlink()


@pytest.mark.needs_process_table
class TestRemoveSucceedsPastADirectoryAtTheTaskWrapperSidecarPath:
    def test_the_teardown_is_reported_as_removed(self, remove_env):
        planted = remove_env["state_dir"] / "rmgroup" / "worktrees" / "ws-slug.task-wrapper.json"
        planted.mkdir()
        (planted / "keep.txt").write_text("keep")

        r = _camp(remove_env, "remove", "ws-slug", "--group", "rmgroup")

        assert r.returncode == 0, r.stderr
        assert "Traceback" not in r.stderr, r.stderr
        assert "camp remove: removed worktree 'ws-slug'" in r.stderr, r.stderr
        assert not _manifest_path(remove_env).exists()
        assert (planted / "keep.txt").read_text() == "keep"


class TestCampRemoveOnAHostSwitchedToCmux:
    """On a host switched to cmux, the workspace's session is its cmux row:
    removal closes it before the worktrees go, or last when the caller runs
    in one of the row's own terminals."""

    @pytest.fixture()
    def provisioned(self, inproc_group, monkeypatch):
        import camp.launch.tmux as tmux_mod
        import camp.launch.workspace_processes as workspace_processes
        from camp.group.manifest import workspace_dir

        from .test_stop_cmux import _cmux_host

        g = inproc_group
        _provision_inproc(g, "feat-cmux")
        g["ws_dir"] = workspace_dir("removegroup", "feat-cmux", env=g["env"])
        tmp_path = g["tmp_path"]
        g["env"] = {**g["env"], "CAMP_CONFIG_DIR": str(tmp_path / "config"), "HOME": str(tmp_path / "home")}
        g["cmux_state"] = _cmux_host(
            tmp_path,
            [
                {"id": "ws_target", "name": "removegroup/feat-cmux@h", "terminals": ["term_a", "term_b"]},
                {"id": "ws_near", "name": "removegroup/feat-cmux@h2", "terminals": ["term_near"]},
            ],
            config_dir=tmp_path / "config",
            watch=g["ws_dir"],
        )
        monkeypatch.setattr(tmux_mod, "Tmux", lambda *a, **kw: _FakeTmux(g["ws_dir"], initial=False))
        # The caller alone: no conversation runs and nothing is left to reap.
        me = workspace_processes.Proc(
            pid=os.getpid(), ppid=1, uid=os.getuid(), started="0", comm="python", argv=("python",), cwd=None
        )
        monkeypatch.setattr(workspace_processes, "read_table", lambda **kw: [me])
        return g

    @pytest.mark.parametrize(
        ("terminal", "pids", "workspace_present_at_close", "closed_terminals"),
        [
            (None, {}, True, ["term_a", "term_b"]),
            ("term_near", {}, True, ["term_a", "term_b"]),
            # The caller's own terminal is ended last: ending it ends camp.
            ("term_a", {}, False, ["term_b", "term_a"]),
            # This process is the one term_a runs, whatever the variable says.
            ("term_near", {"term_a": os.getpid()}, False, ["term_b", "term_a"]),
        ],
        ids=["outside-cmux", "in-another-rows-terminal", "in-the-rows-own-terminal",
             "in-the-rows-own-terminal-with-another-rows-id"],
    )
    def test_removal_closes_exactly_the_workspaces_row(
        self, provisioned, monkeypatch, terminal, pids, workspace_present_at_close, closed_terminals
    ):
        g = provisioned
        before = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
        g["cmux_state"].write_text(json.dumps({**before, "pids": pids}), encoding="utf-8")
        env = {**g["env"], **({"CMUX_TUI_TERMINAL_ID": terminal} if terminal else {})}

        _load_cli_module()._cmd_remove_group_cli(["feat-cmux"], g["group"], env, dry_run=False)

        state = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
        assert [r["name"] for r in state["rows"]] == ["removegroup/feat-cmux@h2"]
        assert state["closed_terminals"] == closed_terminals
        assert state["watch_at_close"] == [workspace_present_at_close]
        assert not g["ws_dir"].exists()

    def _run_from_the_rows_own_terminal(self, g, monkeypatch, capsys, *, cwd=None):
        if cwd is not None:
            monkeypatch.chdir(cwd)
        code = 0
        try:
            _load_cli_module()._cmd_remove_group_cli(
                ["feat-cmux"], g["group"], {**g["env"], "CMUX_TUI_TERMINAL_ID": "term_a"}, dry_run=False
            )
        except SystemExit as exc:
            code = exc.code
        return code, capsys.readouterr(), json.loads(g["cmux_state"].read_text(encoding="utf-8"))

    @pytest.mark.parametrize(
        ("flags", "still_running", "closed_terminals"),
        [
            ({"refuse_to_end": ["term_b"]}, ["term_b", "term_a"], []),
            ({"refuse_to_end": ["term_a"]}, ["term_a"], ["term_b"]),
            # Opened after the removal read the row for the last time but one.
            ({"opens_during_stop": [None, None, "term_new"]}, ["term_new", "term_a"], ["term_b"]),
            ({"row_close_fails": True}, ["removegroup/feat-cmux@h", "term_a"], ["term_b"]),
        ],
        ids=["another-terminal-refuses", "the-callers-terminal-refuses", "a-terminal-opened-meanwhile",
             "the-row-does-not-close"],
    )
    def test_a_final_close_that_fails_exits_nonzero_naming_what_still_runs(
        self, provisioned, monkeypatch, capsys, flags, still_running, closed_terminals
    ):
        g = provisioned
        g["cmux_state"].write_text(
            json.dumps({**json.loads(g["cmux_state"].read_text(encoding="utf-8")), **flags}), encoding="utf-8"
        )

        code, captured, state = self._run_from_the_rows_own_terminal(g, monkeypatch, capsys, cwd=g["ws_dir"])

        assert code == 1
        still = captured.err.split("still running: ", 1)[1].splitlines()[0]
        assert [name for name in still_running if name not in still] == []
        assert not any(t in still for t in closed_terminals)
        assert state["closed_terminals"] == closed_terminals
        # While another terminal is what still runs, the row still shows the
        # caller's own, where the message is read.
        own_shown = any("term_a" in r["terminals"] for r in state["rows"])
        assert own_shown == (flags.get("refuse_to_end") != ["term_a"])
        # A failed removal hands the shell no path to move to.
        assert captured.out == ""
        assert not g["ws_dir"].exists()

    def test_a_final_close_cmux_does_not_answer_exits_nonzero(self, provisioned, monkeypatch, capsys):
        """cmux answers until the row is found to hold the caller, then stops."""
        from camp.provision import reconcile

        g = provisioned
        real_break = reconcile.reconcile_break

        def break_then_silence(*args, **kwargs):
            result = real_break(*args, **kwargs)
            state = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
            g["cmux_state"].write_text(json.dumps({**state, "unanswered": True}), encoding="utf-8")
            return result

        monkeypatch.setattr(reconcile, "reconcile_break", break_then_silence)

        code, captured, state = self._run_from_the_rows_own_terminal(g, monkeypatch, capsys)

        assert code == 1
        assert "the cmux app is not running" in captured.err
        assert "still running: cmux row removegroup/feat-cmux@h" in captured.err
        assert len(state["rows"]) == 2

    def test_a_removal_run_in_tmux_does_not_kill_the_shell_it_is_viewed_through(self, provisioned, monkeypatch):
        import camp.launch.tmux as tmux_mod
        import camp.launch.workspace_processes as workspace_processes

        g = provisioned

        class ShownInTermA(_FakeTmux):
            def clients_showing(self, pids):
                return [5010]

        def proc(pid, ppid, comm, cwd=None):
            return workspace_processes.Proc(
                pid=pid, ppid=ppid, uid=os.getuid(), started="0", comm=comm, argv=(comm,), cwd=cwd
            )

        table = [
            proc(5002, 1, "sh", str(g["ws_dir"])), proc(5010, 5002, "tmux: client", str(g["ws_dir"])),
            proc(5099, 1, "node", str(g["ws_dir"])),
            proc(6000, 1, "tmux: server"), proc(os.getpid(), 6000, "python"),
        ]
        killed = []
        monkeypatch.setattr(tmux_mod, "Tmux", lambda *a, **kw: ShownInTermA(g["ws_dir"], initial=False))
        monkeypatch.setattr(workspace_processes, "read_table", lambda **kw: table)
        monkeypatch.setattr(
            workspace_processes, "kill_processes", lambda procs, **kw: killed.extend(p.pid for p in procs) or []
        )
        before = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
        g["cmux_state"].write_text(json.dumps({**before, "pids": {"term_a": 5002}}), encoding="utf-8")

        _load_cli_module()._cmd_remove_group_cli(["feat-cmux"], g["group"], g["env"], dry_run=False)

        assert killed == [5099]
        state = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
        assert state["closed_terminals"] == ["term_b", "term_a"]

    @pytest.mark.parametrize("terminal", [None, "term_b"], ids=["unset", "stale-id-of-this-row"])
    def test_a_forced_removal_that_cannot_tell_where_it_runs_closes_the_session_last(
        self, provisioned, monkeypatch, terminal
    ):
        """term_a is the one the caller is really in: ending it hangs up on
        the caller, and the rest of the session is ended all the same."""
        import signal

        import camp.launch.workspace_processes as workspace_processes

        def hung_up(*_):
            raise AssertionError("the hangup ended the removal")

        def unreadable(**kw):
            raise workspace_processes.ProcessTableUnreadable("no table here")

        g = provisioned
        monkeypatch.setattr(workspace_processes, "read_table", unreadable)
        before = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
        g["cmux_state"].write_text(json.dumps({**before, "hangs_up": {"term_a": os.getpid()}}), encoding="utf-8")
        env = {**g["env"], **({"CMUX_TUI_TERMINAL_ID": terminal} if terminal else {})}

        previous = signal.signal(signal.SIGHUP, hung_up)
        try:
            _load_cli_module()._cmd_remove_group_cli(["feat-cmux", "--force"], g["group"], env, dry_run=False)
        finally:
            signal.signal(signal.SIGHUP, previous)

        state = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
        assert state["closed_terminals"] == ["term_a", "term_b"]
        assert ["tab", "tab_term_a", "close"] not in state["calls"]
        assert state["watch_at_close"] == [False]
        assert not g["ws_dir"].exists()

    def test_dry_run_names_the_row_it_would_stop_and_closes_nothing(self, provisioned, capsys):
        g = provisioned

        _load_cli_module()._cmd_remove_group_cli(["feat-cmux"], g["group"], g["env"], dry_run=True)

        state = json.loads(g["cmux_state"].read_text(encoding="utf-8"))
        assert "would stop cmux row removegroup/feat-cmux@h" in capsys.readouterr().err
        assert len(state["rows"]) == 2
        assert g["ws_dir"].is_dir()
