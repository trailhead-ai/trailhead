"""Tests for run_dir.py: where a run's directory lives, who may write it, and
that every step and attempt position comes from the event log.

Every repository is a real git repo under tmp_path; the cache root, home, camp
config and vault are all redirected into tmp_path so nothing touches the live
install. Host identity is a hosts.toml in a per-host camp config directory.
"""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import events  # noqa: E402
import run_dir  # noqa: E402

SCRIPT = SCRIPTS / "run_dir.py"
SPEC = "a-spec"


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")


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


def env_for(tmp_path: Path, host: str | None = "hosta", **extra) -> dict:
    cfg = tmp_path / f"camp-config-{host}"
    cfg.mkdir(exist_ok=True)
    if host:
        (cfg / "hosts.toml").write_text(f'self_name = "{host}"\n')
    return {
        "HOME": str(tmp_path / "home"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "CAMP_CONFIG_DIR": str(cfg),
        "PATH": os.environ["PATH"],
        **extra,
    }


@pytest.fixture
def env(tmp_path):
    return env_for(tmp_path)


@pytest.fixture
def vault(tmp_path) -> Path:
    v = tmp_path / "vault"
    v.mkdir()
    return v


@pytest.fixture
def repo(tmp_path) -> Path:
    return make_repo(tmp_path / "repo")


@pytest.fixture
def ws(tmp_path):
    """A camp workspace holding one member checkout; returns (workspace, member)."""
    root = tmp_path / "ws"
    root.mkdir()
    member = make_repo(root / "m")
    manifest = {"group": "grp", "slug": "engine", "owner": "hosta", "members": [{"worktree_path": str(member)}]}
    (root / "manifest.json").write_text(json.dumps(manifest))
    return root, member


def set_owner(root: Path, owner: str | None) -> None:
    path = root / "manifest.json"
    data = json.loads(path.read_text())
    if owner is None:
        data.pop("owner", None)
    else:
        data["owner"] = owner
    path.write_text(json.dumps(data))


class Out:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    @property
    def reason(self) -> str:
        lines = [ln for ln in self.err.splitlines() if "reason-code:" in ln]
        assert lines, f"no reason-code in {self.err!r}"
        return lines[-1].split("reason-code:")[1].strip()

    def fields(self) -> dict:
        return dict(ln.split(": ", 1) for ln in self.out.splitlines() if ": " in ln)


@pytest.fixture
def call(capsys, vault, env):
    def _call(cmd, *args, repo, env=env, stdin=b"", **kw):
        argv = [cmd, "--repo", str(repo), "--vault", str(vault), *args]
        code = run_dir.main(argv, stdin=io.BytesIO(stdin), env=env, **kw)
        c = capsys.readouterr()
        return Out(code, c.out, c.err)

    return _call


def open_run(call, repo, **kw) -> str:
    r = call("open", "--spec", SPEC, repo=repo, **kw)
    assert r.code == 0, r.err
    return r.fields()["run"]


def begin(call, repo, run, step="build", branches="a", **kw):
    args = ["--run", run, "--step", step, "--branches", branches]
    return call("begin", *args, repo=repo, **kw)


def verdict(call, repo, run, branch, context="returned"):
    r = call("check", "--run", run, "--branch", branch, "--context", context, repo=repo)
    assert r.code == 0, r.err
    return r


def attempt_dir(root: Path, seq: int, step: str, branch: str, k: int) -> Path:
    return root / "steps" / f"{seq:04d}-{step}" / branch / f"attempt-{k}"


def log(vault: Path, kind: str | None = None) -> list[dict]:
    found, skips = events.read_events(vault)
    assert not skips
    return [e for e in found if kind is None or e["type"].endswith(f".{kind}.v1")]


def run_root(r: Out) -> Path:
    return Path(r.fields()["run-dir"])


class TestPlacement:
    def test_a_run_in_a_workspace_lands_beside_the_member_checkouts(self, call, ws):
        root, member = ws
        r = call("open", "--spec", SPEC, repo=member)
        assert r.code == 0, r.err
        got = run_root(r)
        assert got == Path(os.path.realpath(root)) / "craft-runs" / r.fields()["run"]
        assert r.fields()["placement"] == "workspace"
        assert not got.is_relative_to(member)

    def test_a_run_outside_a_workspace_lands_in_the_cache_with_private_modes(self, call, repo, tmp_path):
        r = call("open", "--spec", SPEC, repo=repo)
        got = run_root(r)
        assert got == tmp_path / "cache" / "craft" / "runs" / r.fields()["run"]
        assert stat.S_IMODE(got.stat().st_mode) == 0o700
        assert stat.S_IMODE((got / "run.json").stat().st_mode) == 0o600
        run = r.fields()["run"]
        assert begin(call, repo, run).code == 0
        step_dir = got / "steps" / "0001-build"
        assert stat.S_IMODE(step_dir.stat().st_mode) == 0o700
        assert stat.S_IMODE((step_dir / "step.json").stat().st_mode) == 0o600

    @pytest.mark.parametrize("xdg", ["relative/cache", ""])
    def test_a_relative_or_empty_cache_variable_falls_back_to_the_home_cache(self, call, repo, tmp_path, env, xdg):
        e = {**env, "XDG_CACHE_HOME": xdg}
        r = call("open", "--spec", SPEC, repo=repo, env=e)
        assert run_root(r).is_relative_to(tmp_path / "home" / ".cache" / "craft" / "runs")

    def test_run_json_names_the_run_its_spec_and_placement(self, call, repo):
        r = call("open", "--spec", SPEC, repo=repo)
        meta = json.loads((run_root(r) / "run.json").read_text())
        assert (meta["runid"], meta["spec"], meta["placement"], meta["workspace"], meta["host"]) == (
            r.fields()["run"], SPEC, "cache", "none", "hosta")


class TestAllocation:
    def test_a_second_begin_with_an_open_attempt_is_refused(self, call, repo):
        run = open_run(call, repo)
        assert begin(call, repo, run).code == 0
        again = begin(call, repo, run, step="gate")
        assert (again.code, again.reason) == (2, "attempt-open")

    def test_after_a_verdict_begin_takes_the_next_seq_and_the_step_file_and_events_agree(self, call, repo, vault):
        run = open_run(call, repo)
        first = begin(call, repo, run, branches="a,b")
        root = Path(first.out.split("dir: ")[1].split("\n")[0]).parents[3]
        verdict(call, repo, run, "a")
        verdict(call, repo, run, "b")
        second = begin(call, repo, run, step="gate", branches="c")
        assert second.fields()["seq"] == "2"
        meta = json.loads((root / "steps" / "0002-gate" / "step.json").read_text())
        entered = log(vault, "step-entered")[-1]
        started = log(vault, "attempt-started")[-1]
        assert (meta["seq"], meta["step"], meta["branches"]) == (entered["seq"], entered["step"], ["c"])
        assert (started["seq"], started["branch"], started["attempt"]) == (2, "c", 1)

    def test_a_repeated_step_name_gets_a_new_seq(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run, step="build")
        verdict(call, repo, run, "a")
        assert begin(call, repo, run, step="build").fields()["seq"] == "2"

    def test_step_json_holds_the_outcomes_and_the_evidence_each_success_requires(self, call, repo):
        run = open_run(call, repo)
        r = call("begin", "--run", run, "--step", "build", "--task", "t-one", "--outcomes", "DONE,BLOCKED",
                 "--success", "DONE", "--require", "DONE=committed+clean", repo=repo)
        meta = json.loads((Path(r.out.split("dir: ")[1].split("\n")[0]).parents[1] / "step.json").read_text())
        assert meta["task"] == "t-one"
        assert meta["outcomes"] == ["DONE", "BLOCKED"]
        assert meta["success_outcomes"] == ["DONE"]
        assert meta["evidence_required"] == {"DONE": ["committed", "clean"]}


class TestBranchesAndFencing:
    def test_begin_creates_one_attempt_folder_and_event_per_branch(self, call, repo, vault):
        run = open_run(call, repo)
        r = begin(call, repo, run, branches="a,b,c")
        dirs = [Path(ln.split("dir: ")[1]) for ln in r.out.splitlines() if "dir: " in ln]
        assert [d.parent.name for d in dirs] == ["a", "b", "c"]
        assert all(d.is_dir() and d.name == "attempt-1" for d in dirs)
        assert sorted(e["branch"] for e in log(vault, "attempt-started")) == ["a", "b", "c"]

    def test_retry_after_a_failed_verdict_creates_only_that_branchs_next_attempt(self, call, repo, vault):
        run = open_run(call, repo)
        r = begin(call, repo, run, branches="a,b,c")
        step_dir = Path(r.out.split("dir: ")[1].split("\n")[0]).parents[1]
        for b in "abc":
            verdict(call, repo, run, b)
        assert call("retry", "--run", run, "--branch", "b", repo=repo).code == 0
        assert (step_dir / "b" / "attempt-2").is_dir()
        assert not (step_dir / "a" / "attempt-2").exists() and not (step_dir / "c" / "attempt-2").exists()
        assert [e["attempt"] for e in log(vault, "attempt-started") if e["branch"] == "b"] == [1, 2]

    def test_retry_of_an_open_or_valid_attempt_is_refused(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run, branches="a,b")
        assert call("retry", "--run", run, "--branch", "a", repo=repo).reason == "attempt-open"
        assert call("put", "--run", run, "--branch", "b", "--attempt", "1", "--kind", "full",
                    "--text", "x", repo=repo).code == 0
        report = next(Path(call("path", "--run", run, repo=repo).fields()["run-dir"]).glob("steps/*/b/attempt-1"))
        (report / "report.json").write_text("{}")
        verdict(call, repo, run, "b")
        assert call("retry", "--run", run, "--branch", "b", repo=repo).reason == "attempt-valid"

    def test_put_into_a_superseded_attempt_is_refused_and_writes_nothing(self, call, repo):
        run = open_run(call, repo)
        r = begin(call, repo, run, branches="b")
        d1 = Path(r.out.split("dir: ")[1].split("\n")[0])
        verdict(call, repo, run, "b")
        closed = call("put", "--run", run, "--branch", "b", "--attempt", "1", "--kind", "full", "--text", "x", repo=repo)
        assert (closed.code, closed.reason) == (2, "stale-attempt")
        call("retry", "--run", run, "--branch", "b", repo=repo)
        put1 = call("put", "--run", run, "--branch", "b", "--attempt", "1", "--kind", "full", "--text", "old", repo=repo)
        assert (put1.code, put1.reason) == (2, "stale-attempt")
        assert not (d1 / "full.md").exists()
        put2 = call("put", "--run", run, "--branch", "b", "--attempt", "2", "--kind", "full", "--text", "new", repo=repo)
        assert put2.code == 0
        assert (d1.parent / "attempt-2" / "full.md").read_text() == "new\n"


class TestVerdicts:
    @pytest.mark.parametrize(
        "context, with_report, expected",
        [("returned", False, ("failed", "report-missing")),
         ("resume", False, ("interrupted", "report-missing")),
         ("returned", True, ("valid", "report-present")),
         ("resume", True, ("valid", "report-present"))],
    )
    def test_the_verdict_follows_the_report_and_the_context(self, call, repo, vault, context, with_report, expected):
        run = open_run(call, repo)
        r = begin(call, repo, run)
        if with_report:
            (Path(r.out.split("dir: ")[1].split("\n")[0]) / "report.json").write_text('{"k": 1}')
        got = verdict(call, repo, run, "a", context)
        assert (got.fields()["verdict"], got.fields()["reason"]) == expected
        ev = log(vault, "attempt-verdict")[-1]["data"]
        assert (ev["verdict"], ev["reason"]) == expected
        assert ("reportsha" in ev) is with_report
        if with_report:
            assert ev["reportsha"] == events.short_hash(b'{"k": 1}')
            assert ev["reportpath"].endswith("attempt-1/report.json")

    def test_a_verdict_is_written_once_per_attempt(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run)
        verdict(call, repo, run, "a")
        again = call("check", "--run", run, "--branch", "a", "--context", "returned", repo=repo)
        assert again.reason == "attempt-not-open"


class TestLogFirst:
    def test_a_failed_event_write_creates_no_folder(self, call, repo, vault, tmp_path):
        if os.geteuid() == 0:
            pytest.skip("root ignores file modes")
        run = open_run(call, repo)
        host_dir = vault / "events" / "hosta"
        for f in host_dir.iterdir():
            f.chmod(0o400)
        host_dir.chmod(0o500)
        try:
            r = begin(call, repo, run)
        finally:
            host_dir.chmod(0o700)
        assert r.code == 2 and r.reason in ("unwritable", "write-failed")
        assert not (tmp_path / "cache" / "craft" / "runs" / run / "steps").exists()

    def test_a_planted_file_where_the_folder_goes_leaves_the_attempt_open_until_resume_check(self, call, repo, tmp_path):
        run = open_run(call, repo)
        steps = tmp_path / "cache" / "craft" / "runs" / run / "steps"
        steps.mkdir()
        (steps / "0001-build").write_text("in the way")
        assert begin(call, repo, run).code == 2
        assert begin(call, repo, run, step="gate").reason == "attempt-open"
        got = verdict(call, repo, run, "a", "resume")
        assert got.fields()["verdict"] == "interrupted"
        (steps / "0001-build").unlink()
        assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0

    def test_a_torn_line_in_the_event_files_makes_begin_refuse_naming_file_and_line(self, call, repo, vault):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        with month.open("a") as f:
            f.write('{"torn": ')
        r = begin(call, repo, run)
        assert (r.code, r.reason) == (2, "log-gap")
        assert f"{month.relative_to(vault).as_posix()}:2" in r.err

    def test_another_runs_unreadable_event_is_not_a_gap_but_a_line_with_no_run_is(self, call, repo, vault):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        with month.open("a") as f:
            f.write(json.dumps({"runid": "20200101T000000Z-aaaaaa", "type": "x"}) + "\n")
        assert begin(call, repo, run).code == 0

    def test_position_survives_losing_the_cache_directory(self, call, repo, tmp_path):
        import shutil

        run = open_run(call, repo)
        begin(call, repo, run, branches="a,b")
        verdict(call, repo, run, "a")
        shutil.rmtree(tmp_path / "cache")
        s = call("status", "--run", run, "--json", repo=repo)
        data = json.loads(s.out)
        assert data["seq"] == 1 and data["run_dir_present"] is False
        assert data["branches"]["a"]["state"] == "failed" and data["branches"]["b"]["state"] == "open"
        again = begin(call, repo, run, step="gate")
        assert again.reason == "attempt-open"


class TestStatusAndChoosing:
    def test_status_prints_one_line_per_branch_with_counts_and_the_absent_cache_note(self, call, repo, tmp_path):
        import shutil

        run = open_run(call, repo)
        begin(call, repo, run, branches="a")
        verdict(call, repo, run, "a")
        call("retry", "--run", run, "--branch", "a", repo=repo)
        verdict(call, repo, run, "a", "resume")
        call("retry", "--run", run, "--branch", "a", repo=repo)
        verdict(call, repo, run, "a")
        s = call("status", "--run", run, repo=repo)
        line = next(ln for ln in s.out.splitlines() if ln.startswith("branch: a"))
        assert "state: failed attempt: 3 last-verdict: failed reason: report-missing failed: 2 interrupted: 1" in line
        assert "local cache" not in s.out
        shutil.rmtree(tmp_path / "cache")
        assert "local cache" in call("status", "--run", run, repo=repo).out

    def test_two_open_runs_without_run_are_refused_naming_both_and_one_is_chosen(self, call, repo):
        first = open_run(call, repo, token=lambda: "aaaaaa")
        assert begin_without_run(call, repo).fields()["seq"] == "1"
        second = open_run(call, repo, token=lambda: "bbbbbb")
        r = call("begin", "--step", "build", repo=repo)
        assert (r.code, r.reason) == (2, "ambiguous-run")
        assert first in r.err and second in r.err and "pass --run" in r.err
        listing = call("status", repo=repo)
        assert first in listing.out and second in listing.out

    def test_a_closed_run_is_no_longer_a_candidate(self, call, repo):
        first = open_run(call, repo, token=lambda: "aaaaaa")
        call("close", "--run", first, repo=repo)
        second = open_run(call, repo, token=lambda: "bbbbbb")
        assert call("path", repo=repo).fields()["run-dir"].endswith(second)

    def test_a_run_of_another_repository_is_not_chosen_from_the_cache(self, call, repo, tmp_path):
        open_run(call, make_repo(tmp_path / "other"))
        assert call("begin", "--step", "build", repo=repo).reason == "no-open-run"


def begin_without_run(call, repo):
    return call("begin", "--step", "build", "--branches", "a", repo=repo)


class TestClose:
    def test_a_cache_run_is_removed_and_closed_in_the_log(self, call, repo, vault):
        run = open_run(call, repo)
        root = run_root(call("path", "--run", run, repo=repo))
        r = call("close", "--run", run, "--outcome", "failed", repo=repo)
        assert r.code == 0 and not root.exists()
        assert log(vault, "run-closed")[-1]["data"]["outcome"] == "failed"

    def test_a_workspace_run_is_left_in_place_and_closed_in_the_log(self, call, ws, vault):
        _, member = ws
        run = open_run(call, member)
        root = run_root(call("path", "--run", run, repo=member))
        assert call("close", "--run", run, repo=member).code == 0
        assert root.is_dir()
        assert len(log(vault, "run-closed")) == 1

    def test_a_cache_directory_naming_another_run_is_refused_and_not_removed(self, call, repo, vault):
        run = open_run(call, repo)
        root = run_root(call("path", "--run", run, repo=repo))
        meta = json.loads((root / "run.json").read_text())
        meta["runid"] = "20200101T000000Z-aaaaaa"
        (root / "run.json").write_text(json.dumps(meta))
        r = call("close", "--run", run, repo=repo)
        assert (r.code, r.reason) == (2, "outside-runs-root")
        assert root.is_dir() and not log(vault, "run-closed")

    def test_a_closed_run_refuses_further_writes(self, call, ws):
        _, member = ws
        run = open_run(call, member)
        call("close", "--run", run, repo=member)
        assert begin(call, member, run).reason == "run-closed"


class TestHolder:
    def test_a_workspace_run_refuses_writes_off_its_owner_until_the_manifest_owner_is_this_host(
        self, call, ws, tmp_path, vault
    ):
        root, member = ws
        run = open_run(call, member)
        begin(call, member, run)
        other = env_for(tmp_path, "hostb")
        before = (vault / "events").stat().st_mtime, len(log(vault))
        for cmd in (
            ["begin", "--run", run, "--step", "gate"],
            ["put", "--run", run, "--branch", "a", "--attempt", "1", "--kind", "full", "--text", "x"],
            ["check", "--run", run, "--branch", "a", "--context", "returned"],
            ["close", "--run", run],
        ):
            r = call(cmd[0], *cmd[1:], repo=member, env=other)
            assert (r.code, r.reason) == (2, "not-run-holder"), cmd
            assert "hosta" in r.err and "camp transfer" in r.err
        assert len(log(vault)) == before[1]
        assert not list(Path(root / "craft-runs" / run).glob("steps/*/a/attempt-1/full.md"))
        set_owner(root, "hostb")
        assert call("check", "--run", run, "--branch", "a", "--context", "returned", repo=member, env=other).code == 0

    def test_an_ownerless_workspace_is_held_by_the_host_it_is_on(self, call, ws, tmp_path):
        root, member = ws
        set_owner(root, None)
        run = open_run(call, member, env=env_for(tmp_path, None))
        assert begin(call, member, run, env=env_for(tmp_path, None)).code == 0

    def test_a_host_with_no_declared_name_never_matches_a_present_owner(self, call, ws, tmp_path):
        root, member = ws
        run = open_run(call, member)
        r = begin(call, member, run, env=env_for(tmp_path, None), hostname=lambda: "hosta")
        assert r.reason == "not-run-holder"

    def test_a_cache_run_opened_by_one_host_refuses_another(self, call, repo, tmp_path):
        run = open_run(call, repo)
        assert begin(call, repo, run).code == 0
        r = call("close", "--run", run, repo=repo, env=env_for(tmp_path, "hostb"))
        assert (r.code, r.reason) == (2, "not-run-holder")
        assert "hosta" in r.err


class TestConcurrency:
    def _spawn(self, argv, env):
        return subprocess.Popen([sys.executable, str(SCRIPT), *argv], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    def test_two_processes_racing_begin_never_share_a_seq(self, call, repo, vault, env):
        run = open_run(call, repo)
        argv = ["begin", "--repo", str(repo), "--vault", str(vault), "--run", run, "--step", "build"]
        procs = [self._spawn(argv, env) for _ in range(4)]
        results = [(p.wait(timeout=120), p.stdout.read(), p.stderr.read()) for p in procs]
        wins = [out for code, out, _ in results if code == 0]
        assert len(wins) == 1
        assert all("attempt-open" in err for code, _, err in results if code != 0)
        assert [e["seq"] for e in log(vault, "step-entered")] == [1]

    def test_put_waits_for_the_run_lock_another_writer_holds(self, call, repo, vault, env):
        import fcntl

        run = open_run(call, repo)
        r = begin(call, repo, run, branches="b")
        d1 = Path(r.out.split("dir: ")[1].split("\n")[0])
        common = ["--repo", str(repo), "--vault", str(vault), "--run", run, "--branch", "b"]
        fd = os.open(d1.parents[3] / ".lock", os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            put = self._spawn(["put", *common, "--attempt", "1", "--kind", "full", "--text", "late"], env)
            with pytest.raises(subprocess.TimeoutExpired):
                put.wait(timeout=1.0)
            assert not (d1 / "full.md").exists()
        finally:
            os.close(fd)
        assert put.wait(timeout=120) == 0
        assert (d1 / "full.md").read_text() == "late\n"


class TestPathSafety:
    @pytest.mark.parametrize("branch", ["../x", "a/b", "..", "A", "x" * 41])
    def test_a_branch_that_is_not_a_plain_name_is_refused_and_nothing_is_written(self, call, repo, tmp_path, vault, branch):
        run = open_run(call, repo)
        r = call("begin", "--run", run, "--step", "build", "--branches", branch, repo=repo)
        assert (r.code, r.reason) == (2, "unsafe-value")
        assert not log(vault, "step-entered")
        assert not (tmp_path / "x").exists()

    def test_a_runid_with_a_slash_is_refused(self, call, repo):
        assert call("path", "--run", "../../etc/x", repo=repo).reason == "unsafe-value"

    def test_a_symlinked_attempt_folder_is_refused_and_nothing_lands_outside(self, call, repo, tmp_path):
        run = open_run(call, repo)
        r = begin(call, repo, run, branches="b")
        d1 = Path(r.out.split("dir: ")[1].split("\n")[0])
        outside = tmp_path / "outside"
        outside.mkdir()
        d1.rmdir()
        d1.symlink_to(outside)
        put = call("put", "--run", run, "--branch", "b", "--attempt", "1", "--kind", "full", "--text", "x", repo=repo)
        assert (put.code, put.reason) == (2, "symlink")
        assert list(outside.iterdir()) == []

    @pytest.mark.parametrize(
        "step, branches, field",
        [("build", "a" * 33, "branch"), ("a" * 33, "w", "step"), ("a" * 15, "b" * 15, "path")],
    )
    def test_a_name_or_path_the_scrub_would_rewrite_is_refused_at_begin_naming_the_field(
        self, call, repo, vault, step, branches, field
    ):
        run = open_run(call, repo)
        r = call("begin", "--run", run, "--step", step, "--branches", branches, repo=repo)
        assert (r.code, r.reason) == (2, "credential-shaped")
        assert f"the {field} " in r.err
        for other in {"step", "branch", "path"} - {field}:
            assert f"the {other} " not in r.err
        assert "a" * 33 not in r.err
        assert not log(vault, "step-entered")
