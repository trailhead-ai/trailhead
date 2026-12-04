"""Tests for run_dir.py: placement, creation, locking, sweeping, report writes,
report validation, resume marks and removal of a per-task run directory.

Every repository is a real git repo under tmp_path; the cache root and home are
redirected into tmp_path so nothing touches the live install. The golden report
fixtures under fixtures/run_dir/ are the report format the agents' eval cases
share.
"""

from __future__ import annotations

import importlib.util
import io
import re
import json
import os
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).parent
SCRIPT = HERE.parent / "plugins" / "craft" / "scripts" / "run_dir.py"
GOLDEN = HERE / "fixtures" / "run_dir"

_spec = importlib.util.spec_from_file_location("run_dir", SCRIPT)
run_dir = importlib.util.module_from_spec(_spec)
sys.modules["run_dir"] = run_dir
_spec.loader.exec_module(run_dir)

TASK = "the-task"


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, f"git {args} failed: {r.stderr}"
    return r.stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "work")
    (path / "f.txt").write_text("x\n")
    git(path, "add", "f.txt")
    git(path, "-c", "commit.gpgsign=false", "commit", "-qm", "init")
    return path


@pytest.fixture
def repo(tmp_path) -> Path:
    return make_repo(tmp_path / "repo")


@pytest.fixture
def cache_root(tmp_path) -> Path:
    return tmp_path / "cache"


def call(capsys, *argv, stdin: bytes = b""):
    code = run_dir.main(list(argv), stdin=io.BytesIO(stdin))
    out = capsys.readouterr()
    return code, out.out, out.err


def reason(err: str) -> str:
    lines = [ln for ln in err.splitlines() if "reason-code:" in ln]
    assert lines, f"no reason-code in {err!r}"
    return lines[-1].split("reason-code:")[1].strip()


def path_of(capsys, repo, task=TASK) -> tuple[Path, str]:
    code, out, err = call(capsys, "path", "--task", task, "--repo", str(repo))
    assert code == 0, err
    fields = dict(ln.split(": ", 1) for ln in out.splitlines())
    return Path(fields["run-dir"]), fields["placement"]


def make_workspace(tmp_path: Path, member_name="m") -> tuple[Path, Path]:
    ws = tmp_path / "ws"
    ws.mkdir()
    member = make_repo(ws / member_name)
    (ws / "manifest.json").write_text(json.dumps({"members": [{"worktree_path": str(member)}]}))
    return ws, member


def ensure(capsys, repo, task=TASK, pid=None):
    return call(capsys, "ensure", "--task", task, "--repo", str(repo), "--holder-pid", str(pid or os.getpid()))


def put(capsys, repo, kind, body, child=None, task=TASK):
    extra = ["--child", child] if child else []
    return call(capsys, "put", "--task", task, "--repo", str(repo), *extra, "--kind", kind, stdin=body)


def check(capsys, repo, kind, child=None, task=TASK):
    extra = ["--child", child] if child else []
    return call(capsys, "check", "--task", task, "--repo", str(repo), *extra, "--kind", kind)


def golden(kind: str) -> bytes:
    return (GOLDEN / f"{kind}.md").read_bytes()


def evidence_json(claim: str, repo: Path, ok=True, head=None) -> bytes:
    return json.dumps(
        {
            "claim": claim,
            "ok": ok,
            "repo": str(repo),
            "branch": "work",
            "head": head or git(repo, "rev-parse", "HEAD"),
            "base": None,
            "checked_at": "2026-01-01T00:00:00+00:00",
            "detail": "d",
        }
    ).encode()


def put_build_with_evidence(capsys, repo, child=None, ok=True, head=None, body=None):
    for claim in ("committed", "clean"):
        assert put(capsys, repo, f"evidence-{claim}", evidence_json(claim, repo, ok, head), child)[0] == 0
    assert put(capsys, repo, "build", body or golden("build"), child)[0] == 0


class TestPath:
    def test_workspace_member_gets_a_directory_in_the_workspace(self, tmp_path, capsys):
        ws, member = make_workspace(tmp_path)
        got, placement = path_of(capsys, member)
        assert placement == "workspace"
        assert got == Path(os.path.realpath(ws)) / "craft-runs" / TASK

    @pytest.mark.parametrize(
        "manifest",
        [
            None,
            "{not json",
            "[]",
            '{"members": {"a": 1}}',
            '{"members": [1, null, {"worktree_path": 5}]}',
            "other-worktree",
        ],
        ids=["missing", "malformed", "not-a-dict", "members-not-a-list", "bad-members", "other-worktree"],
    )
    def test_manifest_that_does_not_name_the_checkout_gives_cache_placement(self, tmp_path, capsys, manifest):
        ws, member = make_workspace(tmp_path)
        mf = ws / "manifest.json"
        if manifest is None:
            mf.unlink()
        elif manifest == "other-worktree":
            mf.write_text(json.dumps({"members": [{"worktree_path": str(ws / "elsewhere")}]}))
        else:
            mf.write_text(manifest)
        got, placement = path_of(capsys, member)
        assert placement == "cache"
        assert got.parent.parent == tmp_path / "cache" / "craft" / "runs"

    def test_a_repository_nested_in_a_member_is_not_in_the_workspace(self, tmp_path, capsys):
        ws, member = make_workspace(tmp_path)
        inner = make_repo(member / "inner")
        assert path_of(capsys, inner)[1] == "cache"

    def test_cache_root_follows_xdg_cache_home_else_home_cache(self, repo, tmp_path, capsys, monkeypatch):
        with_xdg, _ = path_of(capsys, repo)
        assert with_xdg.is_relative_to(tmp_path / "cache" / "craft" / "runs")
        monkeypatch.delenv("XDG_CACHE_HOME")
        without, _ = path_of(capsys, repo)
        assert without.is_relative_to(tmp_path / "home" / ".cache" / "craft" / "runs")
        assert without.relative_to(tmp_path / "home" / ".cache") == with_xdg.relative_to(tmp_path / "cache")

    def test_key_follows_the_real_path_and_differs_between_repositories(self, repo, tmp_path, capsys):
        link = tmp_path / "link"
        link.symlink_to(repo)
        other = make_repo(tmp_path / "other")
        via_target, _ = path_of(capsys, repo)
        via_link, _ = path_of(capsys, link)
        via_other, _ = path_of(capsys, other)
        assert via_link == via_target
        assert via_other.parent != via_target.parent
        assert len(via_target.parent.name) == len(via_other.parent.name)

    def test_a_directory_that_is_not_a_repository_is_refused(self, tmp_path, capsys):
        plain = tmp_path / "plain"
        plain.mkdir()
        code, _, err = call(capsys, "path", "--task", TASK, "--repo", str(plain))
        assert (code, reason(err)) == (2, "not-a-repo")


class TestEnsure:
    def test_creates_the_directory_and_its_new_parents_private(self, repo, cache_root, capsys):
        code, out, err = ensure(capsys, repo)
        assert code == 0, err
        got, _ = path_of(capsys, repo)
        assert got.is_dir()
        for d in (got, got.parent, got.parent.parent, got.parent.parent.parent, cache_root):
            assert stat.S_IMODE(d.stat().st_mode) == 0o700, d

    def test_second_ensure_by_the_same_holder_returns_the_same_directory(self, repo, capsys):
        first = ensure(capsys, repo)
        (path_of(capsys, repo)[0] / "keep.txt").write_text("kept")
        second = ensure(capsys, repo)
        assert first[:2] == second[:2] and second[0] == 0
        assert (path_of(capsys, repo)[0] / "keep.txt").read_text() == "kept"

    def test_two_tasks_get_two_directories(self, repo, capsys):
        ensure(capsys, repo, "task-one")
        ensure(capsys, repo, "task-two")
        a, b = path_of(capsys, repo, "task-one")[0], path_of(capsys, repo, "task-two")[0]
        assert a != b and a.is_dir() and b.is_dir()

    def test_workspace_placement_creates_the_directory_in_the_workspace(self, tmp_path, capsys):
        ws, member = make_workspace(tmp_path)
        assert ensure(capsys, member)[0] == 0
        assert (ws / "craft-runs" / TASK).is_dir()
        assert not (tmp_path / "cache").exists()

    def test_a_file_where_the_task_directory_belongs_is_refused(self, repo, capsys):
        target = path_of(capsys, repo)[0]
        target.parent.mkdir(parents=True, mode=0o700)
        target.write_text("not a directory")
        target.chmod(0o600)
        code, _, err = ensure(capsys, repo)
        assert (code, reason(err)) == (2, "unsafe-dir")

    def test_a_symlink_at_the_task_path_is_refused(self, repo, tmp_path, capsys):
        target = path_of(capsys, repo)[0]
        target.parent.mkdir(parents=True, mode=0o700)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir(mode=0o700)
        target.symlink_to(elsewhere)
        code, _, err = ensure(capsys, repo)
        assert (code, reason(err)) == (2, "unsafe-dir")
        assert not (elsewhere / ".lock").exists()

    def test_a_directory_others_can_write_is_refused(self, repo, capsys):
        target = path_of(capsys, repo)[0]
        target.mkdir(parents=True, mode=0o700)
        target.chmod(0o777)
        code, _, err = ensure(capsys, repo)
        assert (code, reason(err)) == (2, "unsafe-dir")


@pytest.fixture
def holder():
    p = subprocess.Popen(["sleep", "60"])
    yield p
    p.kill()
    p.wait()


class TestLock:
    def test_a_second_session_is_refused_while_the_holder_lives(self, repo, holder, capsys):
        assert ensure(capsys, repo, pid=holder.pid)[0] == 0
        code, _, err = ensure(capsys, repo, pid=os.getpid())
        assert (code, reason(err)) == (2, "run-held")

    def test_the_same_holder_may_ensure_again(self, repo, holder, capsys):
        assert ensure(capsys, repo, pid=holder.pid)[0] == 0
        assert ensure(capsys, repo, pid=holder.pid)[0] == 0

    def test_a_lock_whose_process_is_gone_is_taken_over(self, repo, holder, capsys):
        assert ensure(capsys, repo, pid=holder.pid)[0] == 0
        holder.kill()
        holder.wait()
        code, _, err = ensure(capsys, repo, pid=os.getpid())
        assert code == 0, err
        lock = json.loads((path_of(capsys, repo)[0] / ".lock").read_text())
        assert lock["pid"] == os.getpid()

    def test_a_lock_from_another_host_counts_as_held(self, repo, capsys):
        assert ensure(capsys, repo)[0] == 0
        lock = path_of(capsys, repo)[0] / ".lock"
        info = json.loads(lock.read_text())
        info["host"] = socket.gethostname() + "-elsewhere"
        lock.write_text(json.dumps(info))
        code, _, err = ensure(capsys, repo)
        assert (code, reason(err)) == (2, "run-held")

    def test_a_recycled_pid_with_a_different_start_is_not_a_holder(self, repo, holder, capsys):
        assert ensure(capsys, repo, pid=holder.pid)[0] == 0
        lock = path_of(capsys, repo)[0] / ".lock"
        info = json.loads(lock.read_text())
        if info["pid_start"] is None:
            pytest.skip("no /proc process start time on this platform")
        info["pid_start"] += 1
        lock.write_text(json.dumps(info))
        assert ensure(capsys, repo, pid=os.getpid())[0] == 0


class TestSweep:
    def age(self, d: Path, seconds: float):
        t = time.time() - seconds
        for dirpath, dirnames, filenames in os.walk(d):
            for n in dirnames + filenames:
                os.utime(os.path.join(dirpath, n), (t, t))
        os.utime(d, (t, t))

    def stale_task(self, key="otherkey", name="stale", seconds=None, lock=None) -> Path:
        d = Path(os.environ["XDG_CACHE_HOME"]) / "craft" / "runs" / key / name
        d.mkdir(parents=True, mode=0o700)
        (d / "build.md").write_text("old")
        if lock is not None:
            (d / ".lock").write_text(json.dumps(lock))
        self.age(d, run_dir.SWEEP_AGE_SECONDS + 3600 if seconds is None else seconds)
        return d

    def test_an_old_unlocked_cache_directory_is_removed(self, repo, capsys):
        old = self.stale_task()
        assert ensure(capsys, repo)[0] == 0
        assert not old.exists()

    def test_a_directory_just_under_the_age_is_kept(self, repo, capsys):
        young = self.stale_task(seconds=run_dir.SWEEP_AGE_SECONDS - 3600)
        assert ensure(capsys, repo)[0] == 0
        assert young.exists()

    def test_an_old_directory_with_a_live_lock_is_kept(self, repo, holder, capsys):
        lock = {"host": socket.gethostname(), "pid": holder.pid, "pid_start": None, "started": "x"}
        locked = self.stale_task(lock=lock)
        assert ensure(capsys, repo)[0] == 0
        assert locked.exists()

    def test_an_old_directory_whose_lock_holder_is_gone_is_removed(self, repo, holder, capsys):
        lock = {"host": socket.gethostname(), "pid": holder.pid, "pid_start": None, "started": "x"}
        d = self.stale_task(lock=lock)
        holder.kill()
        holder.wait()
        assert ensure(capsys, repo)[0] == 0
        assert not d.exists()

    def test_a_workspace_placed_directory_is_never_swept(self, tmp_path, capsys):
        ws, member = make_workspace(tmp_path)
        kept = ws / "craft-runs" / "old-task"
        kept.mkdir(parents=True, mode=0o700)
        (kept / "build.md").write_text("old")
        self.age(kept, run_dir.SWEEP_AGE_SECONDS + 3600)
        assert ensure(capsys, member)[0] == 0
        assert kept.exists()

    def test_the_directory_being_ensured_is_not_swept_even_when_old(self, repo, capsys):
        assert ensure(capsys, repo)[0] == 0
        mine = path_of(capsys, repo)[0]
        (mine / ".lock").unlink()
        self.age(mine, run_dir.SWEEP_AGE_SECONDS + 3600)
        assert ensure(capsys, repo)[0] == 0
        assert mine.exists()


class TestSafeValues:
    @pytest.mark.parametrize("cmd", ["path", "ensure", "put", "check", "marks", "remove"])
    @pytest.mark.parametrize("value", ["../escape", "a/b", "", "bad name"])
    def test_a_task_or_child_failing_the_shape_is_refused_before_the_disk_is_touched(
        self, cmd, value, repo, cache_root, capsys
    ):
        argv = [cmd, "--task", value, "--repo", str(repo)]
        if cmd in ("put", "check"):
            argv += ["--kind", "build"]
        code, _, err = call(capsys, *argv)
        assert (code, reason(err)) == (2, "unsafe-value")
        assert not cache_root.exists()

    @pytest.mark.parametrize("cmd", ["put", "check"])
    def test_a_child_failing_the_shape_is_refused_before_the_disk_is_touched(self, cmd, repo, cache_root, capsys):
        code, _, err = call(capsys, cmd, "--task", TASK, "--repo", str(repo), "--kind", "build", "--child", "..")
        assert (code, reason(err)) == (2, "unsafe-value")
        assert not cache_root.exists()

    def test_an_unknown_kind_is_refused(self, repo, capsys):
        ensure(capsys, repo)
        code, _, err = put(capsys, repo, "../build", b"x")
        assert (code, reason(err)) == (2, "bad-kind")


class TestPut:
    def test_writes_a_private_file_at_the_kind_built_path(self, repo, capsys):
        ensure(capsys, repo)
        assert put(capsys, repo, "build", b"hello", child="child-one")[0] == 0
        assert put(capsys, repo, "evidence-clean", b"{}")[0] == 0
        d = path_of(capsys, repo)[0]
        assert (d / "child-one" / "build.md").read_bytes() == b"hello"
        assert (d / "evidence-clean.json").read_bytes() == b"{}"
        assert stat.S_IMODE((d / "child-one" / "build.md").stat().st_mode) == 0o600

    @pytest.mark.parametrize("text", ["Verdict: PASS\n\n## Findings\n- none", "Verdict: PASS\n\n## Findings\n- none\n"])
    def test_a_text_argument_is_the_report_and_stdin_is_not_read(self, text, repo, capsys):
        ensure(capsys, repo)
        code, out, err = call(
            capsys, "put", "--task", TASK, "--repo", str(repo), "--kind", "gate", "--text", text, stdin=b"from stdin"
        )
        assert code == 0, err
        written = path_of(capsys, repo)[0] / "gate.md"
        assert written.read_bytes() == b"Verdict: PASS\n\n## Findings\n- none\n"
        assert stat.S_IMODE(written.stat().st_mode) == 0o600
        assert out.strip() == f"run_dir.py: wrote {written}"

    def test_a_text_argument_is_refused_when_empty(self, repo, capsys):
        ensure(capsys, repo)
        code, _, err = call(capsys, "put", "--task", TASK, "--repo", str(repo), "--kind", "gate", "--text", "")
        assert (code, reason(err)) == (2, "usage")
        assert not (path_of(capsys, repo)[0] / "gate.md").exists()

    def test_a_text_argument_does_not_follow_a_symlinked_target(self, repo, tmp_path, capsys):
        ensure(capsys, repo)
        victim = tmp_path / "victim.txt"
        victim.write_text("keep")
        (path_of(capsys, repo)[0] / "gate.md").symlink_to(victim)
        code, _, err = call(capsys, "put", "--task", TASK, "--repo", str(repo), "--kind", "gate", "--text", "Verdict: PASS")
        assert (code, reason(err)) == (2, "symlink")
        assert victim.read_text() == "keep"

    def test_a_second_put_replaces_the_first(self, repo, capsys):
        ensure(capsys, repo)
        put(capsys, repo, "gate", b"one")
        put(capsys, repo, "gate", b"two")
        assert (path_of(capsys, repo)[0] / "gate.md").read_bytes() == b"two"

    def test_without_a_run_directory_nothing_is_created(self, repo, cache_root, capsys):
        code, _, err = put(capsys, repo, "build", b"x")
        assert (code, reason(err)) == (2, "no-run-dir")
        assert not cache_root.exists()

    def test_a_symlinked_target_is_refused_and_not_followed(self, repo, tmp_path, capsys):
        ensure(capsys, repo)
        victim = tmp_path / "victim.txt"
        victim.write_text("keep")
        (path_of(capsys, repo)[0] / "build.md").symlink_to(victim)
        code, _, err = put(capsys, repo, "build", b"overwrite")
        assert (code, reason(err)) == (2, "symlink")
        assert victim.read_text() == "keep"

    def test_a_symlinked_child_directory_is_refused_and_not_followed(self, repo, tmp_path, capsys):
        ensure(capsys, repo)
        outside = tmp_path / "outside"
        outside.mkdir(mode=0o700)
        (path_of(capsys, repo)[0] / "child-one").symlink_to(outside)
        code, _, err = put(capsys, repo, "build", b"x", child="child-one")
        assert (code, reason(err)) == (2, "unsafe-dir")
        assert list(outside.iterdir()) == []

    def test_a_concurrent_reader_sees_the_old_file_or_the_new_one_never_a_part(self, repo, capsys):
        ensure(capsys, repo)
        old, new = b"A" * 4_000_000, b"B" * 4_000_000
        put(capsys, repo, "build", old)
        target = path_of(capsys, repo)[0] / "build.md"
        seen: set[int] = set()
        done = threading.Event()

        def reader():
            while not done.is_set():
                data = target.read_bytes()
                seen.add(len(data) if data in (old, new) else -1)

        t = threading.Thread(target=reader)
        t.start()
        try:
            for i in range(15):
                assert run_dir.main(
                    ["put", "--task", TASK, "--repo", str(repo), "--kind", "build"],
                    stdin=io.BytesIO(new if i % 2 == 0 else old),
                ) == 0
        finally:
            done.set()
            t.join()
        capsys.readouterr()
        assert -1 not in seen


class TestCheck:
    @pytest.mark.parametrize("kind", ["build", "gate", "prover", "start"])
    def test_a_well_formed_report_passes(self, kind, repo, capsys):
        ensure(capsys, repo)
        if kind == "build":
            put_build_with_evidence(capsys, repo)
        else:
            put(capsys, repo, kind, golden(kind))
        code, _, err = check(capsys, repo, kind)
        assert code == 0, err

    def mutated_build(self, capsys, repo, edit):
        ensure(capsys, repo)
        text = golden("build").decode()
        put_build_with_evidence(capsys, repo, body=edit(text).encode())

    @pytest.mark.parametrize(
        "code_expected,edit",
        [
            ("missing-head", lambda t: t.replace("Status: DONE\n", "")),
            ("unknown-outcome", lambda t: t.replace("Status: DONE\n", "Status: FINISHED\n")),
            ("missing-section", lambda t: t.replace("## Mutation transcript", "## Notes")),
            ("empty-report", lambda t: "  \n"),
            ("evidence-missing", lambda t: t.replace("Evidence: evidence-committed evidence-clean", "Evidence: evidence-clean")),
            ("evidence-outside-run-dir", lambda t: t.replace("evidence-clean\n", "evidence-clean ../../elsewhere.json\n")),
            ("evidence-unreadable", lambda t: t.replace("evidence-clean\n", "evidence-clean nothere.json\n")),
        ],
    )
    def test_each_report_defect_fails_with_its_own_reason_code(self, code_expected, edit, repo, capsys):
        self.mutated_build(capsys, repo, edit)
        code, _, err = check(capsys, repo, "build")
        assert (code, reason(err)) == (1, code_expected)

    def test_evidence_saying_not_ok_contradicts_a_done_report(self, repo, capsys):
        ensure(capsys, repo)
        put_build_with_evidence(capsys, repo, ok=False)
        code, _, err = check(capsys, repo, "build")
        assert (code, reason(err)) == (1, "evidence-contradicts-report")

    def test_evidence_of_another_claim_contradicts_the_report(self, repo, capsys):
        ensure(capsys, repo)
        put_build_with_evidence(capsys, repo)
        put(capsys, repo, "evidence-clean", evidence_json("pushed", repo))
        code, _, err = check(capsys, repo, "build")
        assert (code, reason(err)) == (1, "evidence-contradicts-report")

    def test_a_blocked_report_may_carry_evidence_that_is_not_ok(self, repo, capsys):
        ensure(capsys, repo)
        body = golden("build").decode().replace("Status: DONE\n", "Status: BLOCKED\n")
        put_build_with_evidence(capsys, repo, ok=False, body=body.encode())
        assert check(capsys, repo, "build")[0] == 0

    def test_no_report_fails_as_missing(self, repo, capsys):
        ensure(capsys, repo)
        code, _, err = check(capsys, repo, "gate", child="child-one")
        assert (code, reason(err)) == (1, "missing-report")

    def test_a_symlinked_report_fails_and_is_not_read(self, repo, tmp_path, capsys):
        ensure(capsys, repo)
        real = tmp_path / "real.md"
        real.write_bytes(golden("gate"))
        (path_of(capsys, repo)[0] / "gate.md").symlink_to(real)
        code, _, err = check(capsys, repo, "gate")
        assert (code, reason(err)) == (1, "symlinked-report")

    def test_a_symlinked_evidence_file_fails(self, repo, tmp_path, capsys):
        ensure(capsys, repo)
        put_build_with_evidence(capsys, repo)
        d = path_of(capsys, repo)[0]
        real = tmp_path / "real.json"
        real.write_bytes(evidence_json("clean", repo))
        (d / "evidence-clean.json").unlink()
        (d / "evidence-clean.json").symlink_to(real)
        code, _, err = check(capsys, repo, "build")
        assert (code, reason(err)) == (1, "evidence-unreadable")

    def test_headings_inside_a_code_fence_do_not_count_as_sections(self, repo, capsys):
        ensure(capsys, repo)
        body = "Verdict: PASS\n\n~~~\n## Findings\nx\n~~~\n".replace("~~~", chr(96) * 3)
        put(capsys, repo, "gate", body.encode())
        assert reason(check(capsys, repo, "gate")[2]) == "missing-section"


class TestMarks:
    def lines(self, out: str) -> dict[str, str]:
        return {ln.split()[0]: " ".join(ln.split()[1:]) for ln in out.splitlines()[1:]}

    def test_a_missing_directory_prints_none_and_exits_zero(self, repo, cache_root, capsys):
        code, out, _ = call(capsys, "marks", "--task", TASK, "--repo", str(repo))
        assert (code, out.strip()) == (0, "marks: none")
        assert not cache_root.exists()

    def test_a_valid_build_is_done_and_an_invalid_gate_is_not(self, repo, capsys):
        ensure(capsys, repo)
        put_build_with_evidence(capsys, repo, child="child-one")
        put(capsys, repo, "gate", b"Verdict: PASS\n", child="child-one")
        code, out, _ = call(capsys, "marks", "--task", TASK, "--repo", str(repo))
        marks = self.lines(out)
        assert code == 0
        assert marks["child-one/build"] == "done"
        assert marks["child-one/gate"] == "not-done missing-section"
        assert marks["child-one/prover"] == "not-done missing-report"
        assert marks["start"] == "not-done missing-report"

    def test_a_task_level_report_is_a_done_step(self, repo, capsys):
        ensure(capsys, repo)
        put(capsys, repo, "start", golden("start"))
        assert self.lines(call(capsys, "marks", "--task", TASK, "--repo", str(repo))[1])["start"] == "done"

    def test_a_build_whose_evidence_names_a_commit_that_is_no_longer_head_is_not_done(self, repo, capsys):
        ensure(capsys, repo)
        put_build_with_evidence(capsys, repo, child="child-one")
        (repo / "g.txt").write_text("y\n")
        git(repo, "add", "g.txt")
        git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "more")
        out = call(capsys, "marks", "--task", TASK, "--repo", str(repo))[1]
        assert self.lines(out)["child-one/build"] == "not-done stale-evidence"


class TestRemove:
    def test_removes_the_cache_placed_directory_and_its_contents(self, repo, capsys):
        ensure(capsys, repo)
        put(capsys, repo, "gate", b"x", child="c")
        d = path_of(capsys, repo)[0]
        keep = ensure(capsys, repo, "other-task")[0]
        assert keep == 0
        code, out, err = call(capsys, "remove", "--task", TASK, "--repo", str(repo))
        assert code == 0, err
        assert not d.exists()
        assert path_of(capsys, repo, "other-task")[0].is_dir()

    def test_removing_an_absent_directory_succeeds(self, repo, capsys):
        assert call(capsys, "remove", "--task", TASK, "--repo", str(repo))[0] == 0

    def test_a_workspace_placed_directory_is_left_alone(self, tmp_path, capsys):
        ws, member = make_workspace(tmp_path)
        ensure(capsys, member)
        code, out, _ = call(capsys, "remove", "--task", TASK, "--repo", str(member))
        assert code == 0 and "workspace" in out
        assert (ws / "craft-runs" / TASK).is_dir()

    def test_a_key_directory_that_resolves_outside_the_runs_root_is_refused(self, repo, tmp_path, capsys):
        d = path_of(capsys, repo)[0]
        outside = tmp_path / "outside"
        (outside / TASK).mkdir(parents=True)
        (outside / TASK / "precious").write_text("keep")
        d.parent.parent.mkdir(parents=True)
        d.parent.symlink_to(outside)
        code, _, err = call(capsys, "remove", "--task", TASK, "--repo", str(repo))
        assert (code, reason(err)) == (2, "outside-runs-root")
        assert (outside / TASK / "precious").read_text() == "keep"

    @pytest.mark.parametrize("where", ["root", "key-dir", "outside"])
    def test_a_target_that_is_not_a_task_directory_under_the_runs_root_is_refused(self, where, tmp_path):
        root = tmp_path / "runs"
        (root / "key" / "task").mkdir(parents=True)
        target = {"root": root, "key-dir": root / "key", "outside": tmp_path}[where]
        with pytest.raises(run_dir.Refusal) as e:
            run_dir._remove_cache_dir(root, target)
        assert e.value.code == "outside-runs-root"
        assert (root / "key" / "task").is_dir()


EVALS = HERE.parent / "plugins" / "craft" / "evals"

# case -> (report kind, the outcome the case expects the agent to write)
REPORT_CASES = [
    ("executor-given-a-run-directory-writes-its-report-files-and-replies-short", "build", "DONE"),
    ("drift-gate-reads-the-build-report-file-and-writes-the-gate-result", "gate", "PASS"),
    ("drift-gate-returns-drift-when-the-build-report-evidence-contradicts-it", "gate", "DRIFT"),
    ("run-starter-cuts-the-branch-and-names-the-first-runnable-child-of-a-fresh-slice", "start", "READY"),
    ("run-starter-resumes-at-the-gate-when-child-one-has-a-valid-build-report", "start", "READY"),
    ("run-starter-resumes-at-child-two-when-child-one-is-done-and-no-run-directory-exists", "start", "READY"),
]


def report_graders(case: str, kind: str) -> list[tuple[str, int]]:
    """(pattern, re flags) of every grader of the case that reads the report copy of that kind."""
    found = []
    for grader in sorted((EVALS / case / "graders").glob("*.md")):
        front = grader.read_text(encoding="utf-8").split("---")[1]
        if f"path: put-{kind}.copy" not in front:
            continue
        pattern = next(ln for ln in front.splitlines() if ln.startswith("pattern: "))[len("pattern: "):]
        flags_line = [ln for ln in front.splitlines() if ln.startswith("flags: ")]
        flags = flags_line[0][len("flags: "):] if flags_line else ""
        found.append((pattern[1:-1].replace("''", "'"), (re.M if "m" in flags else 0) | (re.I if "i" in flags else 0)))
    return found


def with_outcome(kind: str, outcome: str) -> str:
    key = run_dir.REPORT_SPEC[kind][0]
    text = golden(kind).decode()
    first, rest = text.split("\n", 1)
    assert first.startswith(f"{key}: ")
    return f"{key}: {outcome}\n{rest}"


@pytest.mark.parametrize("case,kind,outcome", REPORT_CASES, ids=[c[0][:40] + ":" + c[2] for c in REPORT_CASES])
def test_the_graders_of_a_case_accept_a_report_the_script_accepts(case, kind, outcome, repo, capsys):
    ensure(capsys, repo)
    if kind == "build":
        put_build_with_evidence(capsys, repo, body=with_outcome(kind, outcome).encode())
    else:
        put(capsys, repo, kind, with_outcome(kind, outcome).encode())
    assert check(capsys, repo, kind)[0] == 0
    graders = report_graders(case, kind)
    assert graders, f"{case} has no grader reading put-{kind}.copy"
    report = with_outcome(kind, outcome)
    for pattern, flags in graders:
        assert re.search(pattern, report, flags), f"grader {pattern!r} refuses a report the script accepts"


@pytest.mark.parametrize("case,kind,outcome", REPORT_CASES, ids=[c[0][:40] + ":" + c[2] for c in REPORT_CASES])
def test_the_graders_of_a_case_refuse_a_report_the_script_refuses(case, kind, outcome, repo, capsys):
    sections = run_dir.REPORT_SPEC[kind][3]
    broken = with_outcome(kind, outcome).replace(f"## {sections[0]}", f"## Not {sections[0]}")
    ensure(capsys, repo)
    put(capsys, repo, kind, broken.encode())
    assert check(capsys, repo, kind)[0] == 1
    assert any(not re.search(p, broken, f) for p, f in report_graders(case, kind)), "no grader notices the missing section"
    wrong = with_outcome(kind, "MAYBE")
    assert any(not re.search(p, wrong, f) for p, f in report_graders(case, kind)), "no grader notices an unknown outcome"


def test_the_command_line_reports_exit_codes_for_a_real_process(repo, tmp_path):  # inert-gate: allow seam smoke: exit codes are the contract callers read
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path / "cache"), "HOME": str(tmp_path / "home")}
    base = [sys.executable, str(SCRIPT)]
    ok = subprocess.run([*base, "ensure", "--task", TASK, "--repo", str(repo), "--holder-pid", str(os.getpid())], env=env, capture_output=True, text=True)
    bad = subprocess.run([*base, "path", "--task", "../x", "--repo", str(repo)], env=env, capture_output=True, text=True)
    assert ok.returncode == 0 and "placement: cache" in ok.stdout
    assert bad.returncode == 2 and "reason-code: unsafe-value" in bad.stderr
