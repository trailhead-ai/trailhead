"""Tests for run_dir.py: where a run's directory lives, who may write it, and
that every step and attempt position comes from the event log.

Every repository is a real git repo under tmp_path; the cache root, home, camp
config and vault are all redirected into tmp_path so nothing touches the live
install. Host identity is a hosts.toml in a per-host camp config directory.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import events  # noqa: E402
import evidence  # noqa: E402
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
    git(
        path,
        "-c", "commit.gpgsign=false",
        "-c", "user.name=T",
        "-c", "user.email=t@example.com",
        "commit", "-qm", "init",
    )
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


def begin(call, repo, run, step="build", branches="a", require=None, **kw):
    args = ["--run", run, "--step", step, "--branches", branches, "--outcomes", "DONE,BLOCKED", "--success", "DONE"]
    if require:
        args += ["--require", require]
    return call("begin", *args, repo=repo, **kw)


def attempt_of(r: Out) -> Path:
    return Path(r.out.split("dir: ")[1].split("\n")[0])


def good_report(**over) -> dict:
    base = {"outcome": "DONE", "summary": "Built it.\nTests pass.", "decision": None, "files": [], "evidence": []}
    return {**base, **over}


def put_report(call, repo, run, body, branch="a", attempt=1, seq=1) -> Out:
    return call(
        "put",
        "--run",
        run,
        "--branch",
        branch,
        "--seq",
        str(seq),
        "--attempt",
        str(attempt),
        "--kind",
        "report",
        stdin=json.dumps(body).encode(),
        repo=repo,
    )


def verdict(call, repo, run, branch, context="returned", attempt=1):
    r = call("check", "--run", run, "--branch", branch, "--attempt", str(attempt), "--context", context, repo=repo)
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

    def test_a_run_opened_from_the_workspace_root_lands_in_the_workspace(self, call, ws):
        root, _member = ws
        r = call("open", "--spec", SPEC, repo=root)
        assert r.code == 0, r.err
        assert run_root(r) == Path(os.path.realpath(root)) / "craft-runs" / r.fields()["run"]
        assert r.fields()["placement"] == "workspace"

    @pytest.mark.parametrize("opened_at,used_at", [("root", "member"), ("member", "root")])
    def test_the_workspace_root_and_a_member_reach_the_same_run(self, call, ws, opened_at, used_at):
        where = dict(zip(("root", "member"), ws))
        run = open_run(call, where[opened_at])
        r = begin(call, where[used_at], run)
        assert r.code == 0, r.err
        assert attempt_of(r).is_relative_to(Path(os.path.realpath(ws[0])) / "craft-runs" / run)

    @pytest.mark.parametrize("evidence,verdict_is", [([], "valid"), (["clean"], "failed")])
    def test_a_report_checked_from_the_workspace_root_needs_a_checkout_only_for_the_evidence_it_lists(
        self, call, ws, evidence, verdict_is
    ):
        root, _member = ws
        run = open_run(call, root)
        assert begin(call, root, run).code == 0
        assert put_report(call, root, run, good_report(evidence=evidence)).code == 0

        assert verdict(call, root, run, "a").fields()["verdict"] == verdict_is

    def test_a_workspace_root_inside_another_git_checkout_still_lands_in_the_workspace(self, call, tmp_path):
        outer = make_repo(tmp_path / "outer")
        root = outer / "ws"
        member = make_repo(root / "m")
        (root / "manifest.json").write_text(
            json.dumps({"group": "grp", "slug": "engine", "members": [{"worktree_path": str(member)}]})
        )
        r = call("open", "--spec", SPEC, repo=root)
        assert r.code == 0, r.err
        assert run_root(r) == Path(os.path.realpath(root)) / "craft-runs" / r.fields()["run"]

    def test_a_directory_whose_manifest_names_no_member_under_it_is_not_a_repo(self, call, ws, tmp_path):
        root, _member = ws
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "manifest.json").write_text((root / "manifest.json").read_text())
        r = call("open", "--spec", SPEC, repo=elsewhere)
        assert (r.code, r.reason) == (2, "not-a-repo")

    def test_a_manifest_nested_too_deeply_to_parse_is_not_a_workspace(self, call, ws):
        root, member = ws
        (root / "manifest.json").write_text("[" * 1_000_000 + "]" * 1_000_000)
        r = call("open", "--spec", SPEC, repo=member)
        assert r.code == 0, r.err
        assert r.fields()["placement"] == "cache"

    def test_run_json_names_the_run_its_spec_and_placement(self, call, repo):
        r = call("open", "--spec", SPEC, repo=repo)
        meta = json.loads((run_root(r) / "run.json").read_text())
        assert (meta["runid"], meta["spec"], meta["placement"], meta["workspace"], meta["host"]) == (
            r.fields()["run"],
            SPEC,
            "cache",
            "none",
            "hosta",
        )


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
        r = call(
            "begin",
            "--run",
            run,
            "--step",
            "build",
            "--task",
            "t-one",
            "--outcomes",
            "DONE,BLOCKED",
            "--success",
            "DONE",
            "--require",
            "DONE=committed+clean",
            repo=repo,
        )
        meta = json.loads((Path(r.out.split("dir: ")[1].split("\n")[0]).parents[1] / "step.json").read_text())
        assert meta["task"] == "t-one"
        assert meta["outcomes"] == ["DONE", "BLOCKED"]
        assert meta["success_outcomes"] == ["DONE"]
        assert meta["evidence_required"] == {"DONE": ["committed", "clean"]}

    def test_repeated_require_for_one_outcome_merges_its_claims(self, call, repo):
        run = open_run(call, repo)
        r = call(
            "begin",
            "--run",
            run,
            "--step",
            "build",
            "--outcomes",
            "DONE",
            "--success",
            "DONE",
            "--require",
            "DONE=committed",
            "--require",
            "DONE=clean+committed",
            repo=repo,
        )
        meta = json.loads((attempt_of(r).parents[1] / "step.json").read_text())
        assert meta["evidence_required"] == {"DONE": ["committed", "clean"]}

    @pytest.mark.parametrize("item", ["DONE=", "DONE"])
    def test_a_require_with_no_claims_is_refused_and_writes_nothing(self, call, repo, vault, item):
        run = open_run(call, repo)
        r = begin(call, repo, run, require=item)
        assert (r.code, r.reason) == (2, "usage")
        assert log(vault, "step-entered") == []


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
        assert (
            call(
                "put",
                "--run",
                run,
                "--branch",
                "b",
                "--seq",
                "1",
                "--attempt",
                "1",
                "--kind",
                "full",
                "--text",
                "x",
                repo=repo,
            ).code
            == 0
        )
        assert put_report(call, repo, run, good_report(), branch="b").code == 0
        verdict(call, repo, run, "b")
        assert call("retry", "--run", run, "--branch", "b", repo=repo).reason == "attempt-valid"

    def test_retry_again_opens_a_new_attempt_after_a_valid_one_but_not_over_an_open_one(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run, branches="a,b")
        assert call("retry", "--run", run, "--branch", "a", "--again", repo=repo).reason == "attempt-open"
        assert put_report(call, repo, run, good_report(), branch="b").code == 0
        verdict(call, repo, run, "b")

        again = call("retry", "--run", run, "--branch", "b", "--again", repo=repo)

        assert again.code == 0 and "branch: b attempt: 2" in again.out

    def test_put_into_a_superseded_attempt_is_refused_and_writes_nothing(self, call, repo):
        run = open_run(call, repo)
        r = begin(call, repo, run, branches="b")
        d1 = Path(r.out.split("dir: ")[1].split("\n")[0])
        verdict(call, repo, run, "b")
        closed = call(
            "put",
            "--run",
            run,
            "--branch",
            "b",
            "--seq",
            "1",
            "--attempt",
            "1",
            "--kind",
            "full",
            "--text",
            "x",
            repo=repo,
        )
        assert (closed.code, closed.reason) == (2, "stale-attempt")
        call("retry", "--run", run, "--branch", "b", repo=repo)
        put1 = call(
            "put",
            "--run",
            run,
            "--branch",
            "b",
            "--seq",
            "1",
            "--attempt",
            "1",
            "--kind",
            "full",
            "--text",
            "old",
            repo=repo,
        )
        assert (put1.code, put1.reason) == (2, "stale-attempt")
        assert not (d1 / "full.md").exists()
        put2 = call(
            "put",
            "--run",
            run,
            "--branch",
            "b",
            "--seq",
            "1",
            "--attempt",
            "2",
            "--kind",
            "full",
            "--text",
            "new",
            repo=repo,
        )
        assert put2.code == 0
        assert (d1.parent / "attempt-2" / "full.md").read_text() == "new\n"

    def test_put_from_an_earlier_step_into_the_same_branch_and_attempt_number_is_refused(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run, branches="worker")
        verdict(call, repo, run, "worker")
        second = begin(call, repo, run, branches="worker")
        d2 = attempt_of(second)
        late = call(
            "put",
            "--run",
            run,
            "--branch",
            "worker",
            "--seq",
            "1",
            "--attempt",
            "1",
            "--kind",
            "full",
            "--text",
            "from step one",
            repo=repo,
        )
        assert (late.code, late.reason) == (2, "stale-attempt")
        assert not (d2 / "full.md").exists()
        current = call(
            "put",
            "--run",
            run,
            "--branch",
            "worker",
            "--seq",
            "2",
            "--attempt",
            "1",
            "--kind",
            "full",
            "--text",
            "from step two",
            repo=repo,
        )
        assert current.code == 0
        assert (d2 / "full.md").read_text() == "from step two\n"


class TestVerdicts:
    @pytest.mark.parametrize(
        "context, with_report, expected",
        [
            ("returned", False, ("failed", "report-missing")),
            ("resume", False, ("interrupted", "report-missing")),
            ("returned", True, ("valid", "report-present")),
            ("resume", True, ("valid", "report-present")),
        ],
    )
    def test_the_verdict_follows_the_report_and_the_context(self, call, repo, vault, context, with_report, expected):
        run = open_run(call, repo)
        r = begin(call, repo, run)
        if with_report:
            assert put_report(call, repo, run, good_report()).code == 0
        got = verdict(call, repo, run, "a", context)
        assert (got.fields()["verdict"], got.fields()["reason"]) == expected
        ev = log(vault, "attempt-verdict")[-1]["data"]
        assert (ev["verdict"], ev["reason"]) == expected
        assert ("reportsha" in ev) is with_report
        if with_report:
            assert ev["reportsha"] == events.short_hash((attempt_of(r) / "report.json").read_bytes())
            assert ev["reportpath"].endswith("attempt-1/report.json")

    @pytest.mark.parametrize(
        "reason, mentions",
        [
            ("report-missing", "put the report"),
            ("report-shape", "corrected report"),
            ("step-file-missing", "--outcomes"),
            ("evidence-missing", "evidence.py"),
        ],
    )
    def test_a_failed_verdict_tells_the_reader_to_retry_the_branch(self, call, repo, reason, mentions):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run, require="DONE=clean"))
        if reason == "report-shape":
            (d / "report.json").write_text(json.dumps({"outcome": "DONE"}))
        elif reason == "step-file-missing":
            (d.parents[1] / "step.json").unlink()
            (d / "report.json").write_text(json.dumps(good_report()))
        elif reason == "evidence-missing":
            (d / "report.json").write_text(json.dumps(good_report()))
        got = verdict(call, repo, run, "a")
        assert (got.fields()["verdict"], got.fields()["reason"]) == ("failed", reason)
        assert got.fields()["next"].startswith("retry the branch")
        assert mentions in got.fields()["next"]

    def test_an_annotation_provider_adds_its_fields_to_every_event_a_command_writes(self, call, repo, vault):
        asked = []

        def annotate(kind):
            asked.append(kind)
            return {"opsession": "sess-1", "optotal": {"claude-opus-4-5": {"in": len(asked), "out": 0}}}

        run = open_run(call, repo)
        begin(call, repo, run, annotate=annotate)
        verdict(call, repo, run, "a")  # no annotate here: a command without a provider adds nothing

        by_kind = {e["type"].split(".")[-2]: e["data"] for e in log(vault)}
        assert asked == ["step-entered", "attempt-started"]
        assert by_kind["step-entered"]["opsession"] == "sess-1"
        assert by_kind["attempt-started"]["optotal"] == {"claude-opus-4-5": {"in": 2, "out": 0}}
        assert "opsession" not in by_kind["attempt-verdict"]
        assert "opsession" not in by_kind["run-opened"]

    def test_a_verdict_is_written_once_per_attempt(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run)
        verdict(call, repo, run, "a")
        again = call("check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "returned", repo=repo)
        assert again.reason == "attempt-not-open"

    @pytest.mark.parametrize(
        "report, expected",
        [
            ("valid", ("valid", "report-present")),
            ("missing", ("interrupted", "report-missing")),
            ("invalid", ("failed", "report-not-json")),
        ],
    )
    def test_a_dry_run_check_prints_the_verdict_a_real_one_records_and_writes_no_event(
        self, call, repo, vault, report, expected
    ):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        if report == "valid":
            assert put_report(call, repo, run, good_report()).code == 0
        elif report == "invalid":
            (d / "report.json").write_text("not json")
        before = log(vault)

        dry = call(
            "check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "resume", "--dry-run", repo=repo
        )

        assert dry.code == 0, dry.err
        assert (dry.fields()["verdict"], dry.fields()["reason"]) == expected
        assert log(vault) == before
        real = verdict(call, repo, run, "a", "resume")
        assert (real.fields()["verdict"], real.fields()["reason"]) == expected
        assert len(log(vault, "attempt-verdict")) == 1

    def test_check_with_the_newest_open_attempt_records_its_verdict(self, call, repo, vault):
        run = open_run(call, repo)
        begin(call, repo, run)
        verdict(call, repo, run, "a", "resume", attempt=1)
        assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0

        got = verdict(call, repo, run, "a", "resume", attempt=2)

        assert (got.fields()["verdict"], "attempt: 2" in got.out) == ("interrupted", True)
        assert [e["attempt"] for e in log(vault, "attempt-verdict")] == [1, 2]

    def test_check_below_the_newest_attempt_is_refused_stale_attempt_and_writes_no_event(self, call, repo, vault):
        run = open_run(call, repo)
        begin(call, repo, run)
        verdict(call, repo, run, "a", "resume", attempt=1)
        assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0
        before = log(vault)

        r = call("check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "resume", repo=repo)

        assert (r.code, r.reason) == (2, "stale-attempt")
        assert log(vault) == before

    def test_check_above_the_newest_attempt_is_refused_stale_attempt_and_writes_no_event(self, call, repo, vault):
        run = open_run(call, repo)
        begin(call, repo, run)
        before = log(vault)

        r = call("check", "--run", run, "--branch", "a", "--attempt", "2", "--context", "resume", repo=repo)

        assert (r.code, r.reason) == (2, "stale-attempt")
        assert log(vault) == before

    def test_check_of_the_newest_attempt_that_holds_a_verdict_is_refused_attempt_not_open(self, call, repo, vault):
        run = open_run(call, repo)
        begin(call, repo, run)
        verdict(call, repo, run, "a", "resume", attempt=1)
        before = log(vault)

        r = call("check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "resume", repo=repo)

        assert (r.code, r.reason) == (2, "attempt-not-open")
        assert log(vault) == before

    def test_check_without_an_attempt_is_refused_usage_and_writes_no_event(self, call, repo, vault):
        run = open_run(call, repo)
        begin(call, repo, run)
        before = log(vault)

        r = call("check", "--run", run, "--branch", "a", "--context", "resume", repo=repo)

        assert (r.code, r.reason) == (2, "usage")
        assert log(vault) == before

    def test_in_a_group_step_check_judges_the_attempt_branch_by_branch(self, call, repo, vault):
        run = open_run(call, repo)
        begin(call, repo, run, branches="a,b")
        verdict(call, repo, run, "a", "resume", attempt=1)
        assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0
        before = log(vault)

        a_one = call("check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "resume", repo=repo)
        b_two = call("check", "--run", run, "--branch", "b", "--attempt", "2", "--context", "resume", repo=repo)

        assert (a_one.code, a_one.reason) == (2, "stale-attempt")
        assert (b_two.code, b_two.reason) == (2, "stale-attempt")
        assert log(vault) == before
        assert "branch: b attempt: 1" in verdict(call, repo, run, "b", "resume", attempt=1).out
        assert "branch: a attempt: 2" in verdict(call, repo, run, "a", "resume", attempt=2).out

    @pytest.mark.parametrize(
        "attempt, with_verdict, newest_retried, refused",
        [
            ("1", False, True, "stale-attempt"),
            ("2", False, False, "stale-attempt"),
            ("1", True, False, "attempt-not-open"),
            (None, False, False, "usage"),
        ],
        ids=["below-newest", "above-newest", "newest-with-a-verdict", "no-attempt"],
    )
    def test_a_dry_run_check_is_refused_by_attempt_the_way_a_real_one_is(
        self, call, repo, vault, attempt, with_verdict, newest_retried, refused
    ):
        run = open_run(call, repo)
        begin(call, repo, run)
        if with_verdict or newest_retried:
            verdict(call, repo, run, "a", "resume", attempt=1)
        if newest_retried:
            assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0
        before = log(vault)
        args = ["--attempt", attempt] if attempt else []

        r = call("check", "--run", run, "--branch", "a", *args, "--context", "resume", "--dry-run", repo=repo)

        assert (r.code, r.reason) == (2, refused)
        assert log(vault) == before

    @pytest.mark.parametrize("open_attempt", [1, 2])
    @pytest.mark.parametrize("refusal", ["attempt-open", "stale-attempt"])
    def test_every_remedy_that_names_check_also_names_the_attempt_to_pass(
        self, call, repo, vault, refusal, open_attempt
    ):
        run = open_run(call, repo)
        begin(call, repo, run)
        if open_attempt == 2:
            verdict(call, repo, run, "a", "resume", attempt=1)
            assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0
        if refusal == "attempt-open":
            refused = begin(call, repo, run, step="gate")
        else:
            refused = put_report(call, repo, run, good_report(), attempt=3 - open_attempt)
        assert (refused.code, refused.reason) == (2, refusal)
        remedy = next(ln for ln in refused.err.splitlines() if "run_dir.py: next:" in ln)
        assert re.search(r"\bcheck\b", remedy), remedy
        assert "--attempt" in remedy, (
            f"the {refusal} remedy tells the operator to run check without --attempt: {remedy}"
        )
        shown = json.loads(call("status", "--run", run, "--json", repo=repo).out)["branches"]["a"]["attempt"]
        assert shown == open_attempt

        done = call(
            "check",
            "--run",
            run,
            "--branch",
            "a",
            "--attempt",
            str(shown),
            "--context",
            "resume",
            "--dry-run",
            repo=repo,
        )

        assert done.code == 0, done.err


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
        assert "nothing was written to the log" in r.err
        assert not (tmp_path / "cache" / "craft" / "runs" / run / "steps").exists()

    def test_a_begin_that_fails_after_some_events_landed_names_them_and_how_to_continue(self, call, repo, vault):
        import resource
        import signal

        run = open_run(call, repo)
        begin(call, repo, run, branches="a")
        verdict(call, repo, run, "a")
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        sizes = [len(ln) + 1 for ln in month.read_bytes().splitlines()[-2:]]
        soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
        previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        resource.setrlimit(resource.RLIMIT_FSIZE, (month.stat().st_size + sum(sizes) + 50, hard))
        try:
            r = begin(call, repo, run, step="gate", branches="a,b")
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
            signal.signal(signal.SIGXFSZ, previous)
        assert (r.code, r.reason) == (2, "write-failed")
        assert "nothing was written" not in r.err
        assert "step-entered for seq 2" in r.err and "attempt-started for a" in r.err and "a, b" not in r.err
        assert "check --context resume --attempt 1" in r.err
        assert [(e["seq"], e["branch"]) for e in log(vault)[-2:]] == [(2, "all"), (2, "a")]
        named = re.findall(r"attempt-started for (\w+)", r.err)
        assert named == ["a"]
        for branch in named:
            got = verdict(call, repo, run, branch, "resume", attempt=1)
            assert (got.fields()["verdict"], got.fields()["reason"]) == ("interrupted", "report-missing")

    def test_a_planted_file_where_the_folder_goes_leaves_the_attempt_open_until_resume_check(
        self, call, repo, tmp_path
    ):
        run = open_run(call, repo)
        steps = tmp_path / "cache" / "craft" / "runs" / run / "steps"
        steps.mkdir()
        (steps / "0001-build").write_text("in the way")
        assert begin(call, repo, run, require="DONE=clean").code == 2
        assert begin(call, repo, run, step="gate").reason == "attempt-open"
        got = verdict(call, repo, run, "a", "resume")
        assert got.fields()["verdict"] == "interrupted"
        (steps / "0001-build").unlink()
        bare = call("retry", "--run", run, "--branch", "a", repo=repo)
        assert (bare.code, bare.reason) == (2, "step-file-missing")
        again = call(
            "retry",
            "--run",
            run,
            "--branch",
            "a",
            "--outcomes",
            "DONE,BLOCKED",
            "--success",
            "DONE",
            "--require",
            "DONE=clean",
            repo=repo,
        )
        assert again.code == 0
        assert put_report(call, repo, run, good_report(), attempt=2).code == 0
        got = verdict(call, repo, run, "a", attempt=2)
        assert (got.fields()["verdict"], got.fields()["reason"]) == ("failed", "evidence-missing")

    def _planted_begin(self, call, repo, run, tmp_path):
        """A begin whose step folder cannot be made: its events landed, so branch a's attempt 1 is open."""
        steps = tmp_path / "cache" / "craft" / "runs" / run / "steps"
        steps.mkdir()
        (steps / "0001-build").write_text("in the way")
        return begin(call, repo, run, require="DONE=clean"), steps / "0001-build"

    def _run_the_check_the_remedy_names(self, call, repo, vault, run, refusal):
        next_line = next(ln for ln in refusal.err.splitlines() if "run_dir.py: next:" in ln)
        assert "check" in next_line and "--attempt" in next_line
        status = json.loads(call("status", "--run", run, "--json", repo=repo).out)["branches"]["a"]
        assert (status["state"], status["attempt"]) == ("open", 1)
        bare = call("check", "--run", run, "--branch", "a", "--context", "resume", repo=repo)
        assert (bare.code, bare.reason) == (2, "usage")
        attempt = str(status["attempt"])
        done = call("check", "--run", run, "--branch", "a", "--attempt", attempt, "--context", "resume", repo=repo)
        assert done.code == 0, done.err
        assert (log(vault, "attempt-verdict")[-1]["data"]["verdict"], "attempt: 1" in done.out) == ("interrupted", True)

    def test_the_attempt_open_remedy_names_a_check_that_takes_the_attempt_status_shows_open(
        self, call, repo, vault, tmp_path
    ):
        run = open_run(call, repo)
        self._planted_begin(call, repo, run, tmp_path)

        again = begin(call, repo, run, step="gate")

        assert (again.code, again.reason) == (2, "attempt-open")
        self._run_the_check_the_remedy_names(call, repo, vault, run, again)

    def test_the_folder_failed_remedy_names_a_check_that_takes_the_attempt_status_shows_open(
        self, call, repo, vault, tmp_path
    ):
        run = open_run(call, repo)

        refused, _ = self._planted_begin(call, repo, run, tmp_path)

        assert (refused.code, refused.reason) == (2, "folder-failed")
        self._run_the_check_the_remedy_names(call, repo, vault, run, refused)

    def test_the_step_file_missing_remedy_names_a_check_that_takes_the_attempt_status_shows_open(
        self, call, repo, vault, tmp_path
    ):
        run = open_run(call, repo)
        _, planted = self._planted_begin(call, repo, run, tmp_path)
        planted.unlink()

        refused = put_report(call, repo, run, good_report())

        assert (refused.code, refused.reason) == (2, "step-file-missing")
        self._run_the_check_the_remedy_names(call, repo, vault, run, refused)

    def test_retry_refuses_arguments_that_rebuild_a_different_step_file_and_accepts_the_same_ones(
        self, call, repo, vault
    ):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run, require="DONE=clean"))
        verdict(call, repo, run, "a")
        step_file = d.parents[1] / "step.json"
        recorded = log(vault, "step-entered")[-1]["data"]["stepsha"]
        assert recorded == events.short_hash(
            json.dumps(json.loads(step_file.read_text()), sort_keys=True, separators=(",", ":")).encode()
        )
        step_file.unlink()
        started = len(log(vault, "attempt-started"))
        wrong = call(
            "retry", "--run", run, "--branch", "a", "--outcomes", "DONE,BLOCKED", "--success", "DONE", repo=repo
        )
        assert (wrong.code, wrong.reason) == (2, "step-mismatch")
        assert len(log(vault, "attempt-started")) == started
        assert not (d.parent / "attempt-2").exists() and not step_file.exists()
        same = call(
            "retry",
            "--run",
            run,
            "--branch",
            "a",
            "--outcomes",
            "DONE,BLOCKED",
            "--success",
            "DONE",
            "--require",
            "DONE=clean",
            repo=repo,
        )
        assert same.code == 0
        assert json.loads(step_file.read_text())["evidence_required"] == {"DONE": ["clean"]}

    def test_a_torn_line_in_the_event_files_makes_begin_refuse_naming_file_and_line(self, call, repo, vault):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        with month.open("a") as f:
            f.write('{"torn": ')
        r = begin(call, repo, run)
        assert (r.code, r.reason) == (2, "log-gap")
        assert f"{month.relative_to(vault).as_posix()}:2" in r.err

    def test_an_acknowledged_damaged_line_stops_refusing_while_a_later_damaged_line_still_does(self, call, repo, vault):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        rel = month.relative_to(vault).as_posix()
        with month.open("a") as f:
            f.write('{"torn": ')
        assert begin(call, repo, run).reason == "log-gap"
        before = month.read_bytes()

        ack = call("acknowledge", "--run", run, "--file", rel, "--line", "2", repo=repo)

        assert ack.code == 0, ack.err
        assert month.read_bytes().startswith(before)
        found, _ = events.read_events(vault)
        (event,) = [e for e in found if e["type"].endswith(".line-acknowledged.v1")]
        assert event["data"] == {"file": rel, "line": 2}
        assert begin(call, repo, run).code == 0
        assert call("status", "--run", run, repo=repo).code == 0
        with month.open("a") as f:
            f.write('{"again": ')
        later = len(month.read_text().splitlines())
        r = call("status", "--run", run, repo=repo)
        assert (r.code, r.reason) == (2, "log-gap")
        assert f"{rel}:{later}" in r.err and f"{rel}:2 " not in r.err

    def test_an_unreadable_month_file_cannot_be_acknowledged_and_still_refuses(self, call, repo, vault, tmp_path):
        run = open_run(call, repo)
        other = tmp_path / "other.jsonl"
        other.write_text("{}")
        (vault / "events" / "hostb").mkdir()
        (vault / "events" / "hostb" / "2026-12.jsonl").symlink_to(other)
        r = call("acknowledge", "--run", run, "--file", "events/hostb/2026-12.jsonl", "--line", "0", repo=repo)
        assert (r.code, r.reason) == (2, "not-a-gap")
        assert begin(call, repo, run).reason == "log-gap"

    @pytest.mark.parametrize("line", ["1", "9", "0"])
    def test_acknowledging_a_line_that_is_not_a_gap_is_refused_and_writes_nothing(self, call, repo, vault, line):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        before = month.read_bytes()
        r = call(
            "acknowledge",
            "--run",
            run,
            "--file",
            month.relative_to(vault).as_posix(),
            "--line",
            line,
            repo=repo,
        )
        assert (r.code, r.reason) == (2, "not-a-gap")
        assert month.read_bytes() == before

    def test_a_line_nested_too_deeply_to_parse_makes_begin_refuse_naming_file_and_line(self, call, repo, vault):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        with month.open("a") as f:
            f.write("[" * 1_000_000 + "]" * 1_000_000 + "\n")
        r = begin(call, repo, run)
        assert (r.code, r.reason) == (2, "log-gap")
        assert f"{month.relative_to(vault).as_posix()}:2" in r.err

    def test_a_month_file_with_control_characters_in_its_path_is_named_without_them_and_capped(self, call, repo, vault):
        run = open_run(call, repo)
        host = vault / "events" / ("evil\x1b[2J\nnext: forged" + "n" * 180)
        host.mkdir()
        (host / "2026-12.jsonl").symlink_to(vault / "missing")
        r = begin(call, repo, run)
        assert (r.code, r.reason) == (2, "log-gap")
        reason = next(ln for ln in r.err.splitlines() if ln.startswith("run_dir.py: reason:"))
        assert "events/evil" in reason and len(reason) < 300
        assert "\x1b" not in r.err
        assert [ln for ln in r.err.splitlines() if ln.startswith("run_dir.py: next:")] == [
            f"run_dir.py: next: {run_dir.NEXT_STEP['log-gap']}"
        ]

    def test_another_runs_unreadable_event_is_not_a_gap_but_a_line_with_no_run_is(self, call, repo, vault):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        with month.open("a") as f:
            f.write(json.dumps({"runid": "20200101T000000Z-aaaaaa", "type": "x"}) + "\n")
        assert begin(call, repo, run).code == 0

    def test_a_month_file_that_is_not_a_plain_file_makes_begin_refuse_naming_the_file(
        self, call, repo, vault, tmp_path
    ):
        run = open_run(call, repo)
        other = tmp_path / "other.jsonl"
        other.write_text(json.dumps({"runid": "20200101T000000Z-aaaaaa", "type": "x"}))
        (vault / "events" / "hostb").mkdir()
        (vault / "events" / "hostb" / "2026-12.jsonl").symlink_to(other)
        r = begin(call, repo, run)
        assert (r.code, r.reason) == (2, "log-gap")
        assert "events/hostb/2026-12.jsonl" in r.err

    def test_a_verdict_a_slow_clock_host_stamped_in_the_previous_month_is_part_of_the_position(self, call, repo, vault):
        run = open_run(call, repo)
        begin(call, repo, run)
        year, month = int(run[:4]), int(run[4:6])
        before = f"{year - (month == 1)}-{(month - 2) % 12 + 1:02d}"
        late = events.build_event(
            "attempt-verdict",
            {"verdict": "failed", "reason": "report-missing"},
            host="hostb",
            runid=run,
            workspace="none",
            session="none",
            ritual="craft",
            step="build",
            seq=1,
            branch="a",
            attempt=1,
            spec=SPEC,
            sinceprevms=None,
            time=f"{before}-28T23:59:59.000Z",
        )
        path = vault / "events" / "hostb" / f"{before}.jsonl"
        path.parent.mkdir()
        path.write_text(events.serialize(late) + "\n")
        assert begin(call, repo, run, step="gate").code == 0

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
        verdict(call, repo, run, "a", "resume", attempt=2)
        call("retry", "--run", run, "--branch", "a", repo=repo)
        verdict(call, repo, run, "a", attempt=3)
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
        assert listing.out.splitlines()[0] == "open runs:"
        for run in (first, second):
            assert re.search(rf"^run: {run} spec: {re.escape(SPEC)} since-last-event: \d+s$", listing.out, re.M)
        offered = json.loads(call("status", "--json", repo=repo).out)["open_runs"]
        assert [(r["run"], r["ritual"], r["spec"]) for r in offered] == [
            (first, "craft", SPEC),
            (second, "craft", SPEC),
        ]
        assert all(isinstance(r["since_seconds"], int) for r in offered)
        assert all(set(r) == {"run", "ritual", "spec", "since_seconds", "holder", "held_here"} for r in offered)

    def test_the_open_run_listing_names_each_runs_ritual_and_leaves_out_closed_and_foreign_runs(
        self, call, repo, tmp_path
    ):
        closed = open_run(call, repo, token=lambda: "aaaaaa")
        call("close", "--run", closed, repo=repo)
        slice_run = call("open", "--spec", "s-spec", "--ritual", "slice", repo=repo, token=lambda: "bbbbbb")
        plan_run = call("open", "--spec", "p-spec", "--ritual", "plan", repo=repo, token=lambda: "cccccc")
        foreign = make_repo(tmp_path / "other")
        open_run(call, foreign, token=lambda: "dddddd")

        offered = json.loads(call("status", "--json", repo=repo).out)["open_runs"]

        assert [(r["run"], r["ritual"], r["spec"]) for r in offered] == [
            (slice_run.fields()["run"], "slice", "s-spec"),
            (plan_run.fields()["run"], "plan", "p-spec"),
        ]

    def test_the_open_run_listing_leaves_out_a_run_of_another_workspace(self, call, repo, ws):
        open_run(call, repo, token=lambda: "aaaaaa")
        _, member = ws
        mine = open_run(call, member, token=lambda: "bbbbbb")

        offered = json.loads(call("status", "--json", repo=member).out)["open_runs"]

        assert [r["run"] for r in offered] == [mine]

    def test_status_of_one_named_run_shows_its_placement_and_state_and_a_fixed_set_of_json_fields(self, call, repo):
        run = call("open", "--spec", SPEC, "--ritual", "plan", repo=repo).fields()["run"]
        text = call("status", "--run", run, repo=repo).out
        assert text.splitlines()[0] == f"run: {run} spec: {SPEC} placement: cache state: open"
        assert json.loads(call("status", "--run", run, "--json", repo=repo).out).keys() == {
            "run", "spec", "placement", "state", "seq", "step", "run_dir_present", "branches"
        }

    def test_a_damaged_log_line_is_warned_about_when_listing_runs_but_still_stops_a_write(self, call, repo, vault):
        run = open_run(call, repo)
        month = next((vault / "events" / "hosta").glob("*.jsonl"))
        with month.open("a") as f:
            f.write("not json at all\n")
        listing = call("status", repo=repo)
        assert listing.code == 0
        assert f"run: {run}" in listing.out
        assert f"run_dir.py: warning: skipped {month.relative_to(vault).as_posix()}:2 malformed-line" in listing.err
        write = call("begin", "--step", "build", "--outcomes", "DONE", "--success", "DONE", repo=repo)
        assert (write.code, write.reason) == (2, "log-gap")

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

    @pytest.mark.parametrize("task", ["t-one", None])
    def test_the_closing_event_names_the_task_of_the_runs_current_step_when_it_has_one(self, call, repo, vault, task):
        run = open_run(call, repo)
        args = ["--run", run, "--step", "build", "--outcomes", "DONE", "--success", "DONE"]
        assert call("begin", *args, *(["--task", task] if task else []), repo=repo).code == 0
        verdict(call, repo, run, "worker")
        assert call("close", "--run", run, repo=repo).code == 0
        assert log(vault, "run-closed")[-1].get("task") == task

    @pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
    def test_a_folder_that_cannot_be_removed_is_a_refusal_saying_the_run_is_closed_and_the_folder_left(
        self, call, repo, vault
    ):
        run = open_run(call, repo)
        root = run_root(call("path", "--run", run, repo=repo))
        stuck = root / "stuck"
        stuck.mkdir()
        (stuck / "f").write_text("x")
        stuck.chmod(0o500)
        try:
            r = call("close", "--run", run, repo=repo)
        finally:
            stuck.chmod(0o700)
        assert (r.code, r.reason) == (2, "folder-failed")
        assert "run is closed" in r.err and "left in place" in r.err
        assert "remove the folder by hand" in r.err
        assert root.is_dir() and len(log(vault, "run-closed")) == 1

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

    @pytest.mark.parametrize(
        "damage",
        [None, "not json", "[1]", '{"runid": 7}', "[" * 1_000_000 + "]" * 1_000_000],
        ids=["missing", "not-json", "not-an-object", "runid-not-a-string", "nested-too-deeply"],
    )
    def test_a_cache_run_whose_run_json_is_missing_or_damaged_still_closes_and_is_removed(
        self, call, repo, vault, damage
    ):
        run = open_run(call, repo)
        root = run_root(call("path", "--run", run, repo=repo))
        if damage is None:
            (root / "run.json").unlink()
        else:
            (root / "run.json").write_text(damage)
        r = call("close", "--run", run, repo=repo)
        assert r.code == 0, r.err
        assert not root.exists() and len(log(vault, "run-closed")) == 1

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
            ["put", "--run", run, "--branch", "a", "--seq", "1", "--attempt", "1", "--kind", "full", "--text", "x"],
            ["check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "returned"],
            ["close", "--run", run],
            ["acknowledge", "--run", run, "--file", "events/hosta/2026-12.jsonl", "--line", "2"],
        ):
            r = call(cmd[0], *cmd[1:], repo=member, env=other)
            assert (r.code, r.reason) == (2, "not-run-holder"), cmd
            assert "hosta" in r.err and "camp transfer" in r.err
        assert len(log(vault)) == before[1]
        assert not list(Path(root / "craft-runs" / run).glob("steps/*/a/attempt-1/full.md"))
        set_owner(root, "hostb")
        check = ["check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "returned"]
        assert call(*check, repo=member, env=other).code == 0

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

    def test_the_json_listing_names_the_holder_of_a_workspace_run_and_whether_this_host_is_it(self, call, ws, tmp_path):
        root, member = ws
        run = open_run(call, member)
        here = json.loads(call("status", "--json", repo=member).out)["open_runs"]
        assert [(r["run"], r["holder"], r["held_here"]) for r in here] == [(run, "hosta", True)]
        elsewhere = json.loads(call("status", "--json", repo=member, env=env_for(tmp_path, "hostb")).out)["open_runs"]
        assert [(r["holder"], r["held_here"]) for r in elsewhere] == [("hosta", False)]

    def test_the_json_listing_of_an_ownerless_workspace_has_a_null_holder_held_here(self, call, ws, tmp_path):
        root, member = ws
        set_owner(root, None)
        open_run(call, member, env=env_for(tmp_path, None))
        listing = json.loads(call("status", "--json", repo=member, env=env_for(tmp_path, "hostb")).out)["open_runs"]
        assert [(r["holder"], r["held_here"]) for r in listing] == [(None, True)]

    def test_the_json_listing_of_a_cache_run_names_the_host_that_opened_it(self, call, repo, tmp_path):
        open_run(call, repo)
        here = json.loads(call("status", "--json", repo=repo).out)["open_runs"]
        assert [(r["holder"], r["held_here"]) for r in here] == [("hosta", True)]
        away = json.loads(call("status", "--json", repo=repo, env=env_for(tmp_path, "hostb")).out)["open_runs"]
        assert [(r["holder"], r["held_here"]) for r in away] == [("hosta", False)]

    def test_a_malformed_host_identity_file_does_not_fail_the_listing(self, call, ws, tmp_path):
        root, member = ws
        open_run(call, member)
        bad = env_for(tmp_path, "hosta")
        (Path(bad["CAMP_CONFIG_DIR"]) / "hosts.toml").write_text("self_name = [")
        r = call("status", "--json", repo=member, env=bad)
        assert r.code == 0, r.err
        assert [(x["holder"], x["held_here"]) for x in json.loads(r.out)["open_runs"]] == [("hosta", False)]

    def test_a_cache_run_opened_by_one_host_refuses_another(self, call, repo, tmp_path):
        run = open_run(call, repo)
        assert begin(call, repo, run).code == 0
        r = call("close", "--run", run, repo=repo, env=env_for(tmp_path, "hostb"))
        assert (r.code, r.reason) == (2, "not-run-holder")
        assert "hosta" in r.err


class TestConcurrency:
    def _spawn(self, argv, env):
        return subprocess.Popen(
            [sys.executable, str(SCRIPT), *argv], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )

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
            put = self._spawn(["put", *common, "--seq", "1", "--attempt", "1", "--kind", "full", "--text", "late"], env)
            with pytest.raises(subprocess.TimeoutExpired):
                put.wait(timeout=1.0)
            assert not (d1 / "full.md").exists()
        finally:
            os.close(fd)
        assert put.wait(timeout=120) == 0
        assert (d1 / "full.md").read_text() == "late\n"


class TestPathSafety:
    @pytest.mark.parametrize("branch", ["../x", "a/b", "..", "A", "x" * 41])
    def test_a_branch_that_is_not_a_plain_name_is_refused_and_nothing_is_written(
        self, call, repo, tmp_path, vault, branch
    ):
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
        put = call(
            "put",
            "--run",
            run,
            "--branch",
            "b",
            "--seq",
            "1",
            "--attempt",
            "1",
            "--kind",
            "full",
            "--text",
            "x",
            repo=repo,
        )
        assert (put.code, put.reason) == (2, "symlink")
        assert list(outside.iterdir()) == []

    @pytest.mark.parametrize(
        "step, branches, field",
        [("build", "a" * 33, "branch"), ("a" * 33, "w", "step"), ("a" * 14 + "1", "b" * 15, "path")],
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


class TestReportShape:
    def test_a_valid_report_is_accepted_and_check_records_valid_with_the_files_hash(self, call, repo, vault):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        (d / "notes.md").write_text("n\n")
        body = good_report(files=["notes.md"])
        assert put_report(call, repo, run, body).code == 0
        assert json.loads((d / "report.json").read_text()) == body
        got = verdict(call, repo, run, "a")
        data = log(vault, "attempt-verdict")[-1]["data"]
        assert (got.fields()["verdict"], data["verdict"]) == ("valid", "valid")
        assert data["reportsha"] == events.short_hash((d / "report.json").read_bytes())

    @staticmethod
    def _plant(d: Path, kind: str, tmp_path: Path) -> list[str]:
        """Make an entry of the given kind in attempt folder d and return the files list naming it."""
        outside = tmp_path / "outside.md"
        outside.write_text("secret\n")
        if kind == "evidence-folder":
            (d / "evidence").mkdir()
            return ["evidence"]
        if kind == "fifo":
            os.mkfifo(d / "pipe")
            return ["pipe"]
        if kind == "symlink-to-a-file-inside":
            (d / "notes.md").write_text("n\n")
            (d / "link.md").symlink_to("notes.md")
            return ["link.md"]
        if kind == "symlink-out-of-the-folder":
            (d / "link.md").symlink_to(outside)
            return ["link.md"]
        (d / "real").mkdir()
        (d / "real" / "x.md").write_text("x\n")
        (d / "sub").symlink_to("real")
        return ["sub/x.md"]

    @pytest.mark.parametrize(
        "kind, code",
        [
            ("evidence-folder", "file-not-regular"),
            ("fifo", "file-not-regular"),
            ("symlink-to-a-file-inside", "symlink"),
            ("symlink-out-of-the-folder", "symlink"),
            ("symlinked-folder-component", "symlink"),
        ],
    )
    def test_a_files_entry_that_is_not_a_regular_file_in_the_attempt_folder_is_refused_with_its_code(
        self, call, repo, tmp_path, kind, code
    ):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        listed = self._plant(d, kind, tmp_path)
        r = put_report(call, repo, run, good_report(files=listed))
        assert (r.code, r.reason) == (2, code)
        assert not (d / "report.json").exists()

    def test_a_listed_file_swapped_for_a_symlink_after_put_is_refused_at_check_and_no_verdict_is_recorded(
        self, call, repo, vault, tmp_path
    ):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        (d / "notes.md").write_text("n\n")
        assert put_report(call, repo, run, good_report(files=["notes.md"])).code == 0
        outside = tmp_path / "outside.md"
        outside.write_text("secret\n")
        (d / "notes.md").unlink()
        (d / "notes.md").symlink_to(outside)
        r = call("check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "returned", repo=repo)
        assert (r.code, r.reason) == (2, "symlink")
        assert not log(vault, "attempt-verdict")

    @pytest.mark.parametrize(
        "body, code",
        [
            (good_report(summary="  \n"), "summary-empty"),
            (good_report(outcome="MAYBE"), "outcome-unknown"),
            (
                good_report(decision={"question": "q", "options": ["a", "b"], "recommendation": "c"}),
                "recommendation-not-an-option",
            ),
            (good_report(decision={"question": "q", "options": ["a"], "recommendation": "a"}), "decision-options-few"),
            (good_report(files=["../leak.md"]), "file-outside-attempt"),
            (good_report(files=["absent.md"]), "file-missing"),
            (good_report(evidence=["tested"]), "evidence-claim-unknown"),
        ],
        ids=lambda v: v if isinstance(v, str) else "",
    )
    def test_an_invalid_report_is_refused_with_its_own_code_and_nothing_is_written(self, call, repo, body, code):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        (d.parent / "leak.md").write_text("l\n")
        r = put_report(call, repo, run, body)
        assert (r.code, r.reason) == (2, code)
        assert "next:" in r.err
        assert not (d / "report.json").exists()

    @pytest.mark.parametrize(
        "summary",
        ["a\nb\nc\nd", "x" * 201],
        ids=["more-than-three-lines", "line-over-200-characters"],
    )
    def test_a_summary_over_the_length_cap_is_accepted(self, call, repo, summary):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        assert put_report(call, repo, run, good_report(summary=summary)).code == 0
        assert json.loads((d / "report.json").read_text())["summary"] == summary

    def test_a_report_that_is_not_a_json_object_is_refused(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run)
        r = call(
            "put",
            "--run",
            run,
            "--branch",
            "a",
            "--seq",
            "1",
            "--attempt",
            "1",
            "--kind",
            "report",
            "--text",
            "[1]",
            repo=repo,
        )
        assert (r.code, r.reason) == (2, "report-shape")

    def test_the_limits_of_the_summary_are_accepted(self, call, repo):
        run = open_run(call, repo)
        begin(call, repo, run)
        body = good_report(
            summary="\n".join(["y" * 200] * 3), decision={"question": "q", "options": ["a", "b"], "recommendation": "b"}
        )
        assert put_report(call, repo, run, body).code == 0

    @pytest.mark.parametrize(
        "raw",
        [
            json.dumps(good_report(files=["a\x00b"])).encode(),
            b"[" * 1_000_000 + b"]" * 1_000_000,
            json.dumps(good_report()).encode() + b" " * (run_dir.REPORT_MAX_BYTES + 1),
        ],
        ids=["nul-in-files-entry", "deep-nesting", "oversized"],
    )
    def test_a_report_the_parser_cannot_handle_fails_the_attempt_with_a_verdict(self, call, repo, vault, raw):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        (d / "report.json").write_bytes(raw)
        got = verdict(call, repo, run, "a")
        assert (got.fields()["verdict"], got.fields()["reason"]) == ("failed", "report-unreadable")
        assert log(vault, "attempt-verdict")[-1]["data"]["reason"] == "report-unreadable"
        assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0

    @pytest.mark.parametrize(
        "kind, raw, code",
        [
            ("report", json.dumps(good_report(files=["a\x00b"])).encode(), "report-unreadable"),
            ("report", b" " * (run_dir.REPORT_MAX_BYTES + 1), "too-large"),
            ("full", b"x" * (run_dir.FULL_MAX_BYTES + 1), "too-large"),
        ],
        ids=["nul-in-files-entry", "oversized-report", "oversized-full"],
    )
    def test_put_refuses_input_it_cannot_handle_and_writes_nothing(self, call, repo, kind, raw, code):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        r = call(
            "put", "--run", run, "--branch", "a", "--seq", "1", "--attempt", "1", "--kind", kind, stdin=raw, repo=repo
        )
        assert (r.code, r.reason) == (2, code)
        assert list(d.iterdir()) == []

    def test_put_accepts_a_full_report_larger_than_a_report_may_be(self, call, repo):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        r = call(
            "put",
            "--run",
            run,
            "--branch",
            "a",
            "--seq",
            "1",
            "--attempt",
            "1",
            "--kind",
            "full",
            stdin=b"x" * (run_dir.REPORT_MAX_BYTES + 1),
            repo=repo,
        )
        assert r.code == 0
        assert (d / "full.md").stat().st_size == run_dir.REPORT_MAX_BYTES + 1

    def test_a_report_listing_its_files_by_full_path_inside_the_attempt_folder_is_valid(self, call, repo):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        (d / "notes.md").write_text("n\n")
        (d / "report.json").write_text(json.dumps(good_report(files=[str(d / "notes.md")])))
        got = verdict(call, repo, run, "a")
        assert got.fields()["verdict"] == "valid"

    @pytest.mark.parametrize(
        "listed, code",
        [
            (lambda d: d.parent / "leak.md", "file-outside-attempt"),
            (lambda d: Path(f"{d}/../leak.md"), "file-outside-attempt"),
            (lambda d: Path(f"{d}-other/leak.md"), "file-outside-attempt"),
            (lambda d: d / "sub" / "x.md", "symlink"),
        ],
        ids=["sibling-folder", "climbs-out", "folder-sharing-the-prefix", "through-a-symlinked-folder"],
    )
    def test_a_full_path_that_does_not_reach_a_plain_file_inside_the_attempt_folder_is_refused(
        self, call, repo, listed, code
    ):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        (d.parent / "leak.md").write_text("l\n")
        Path(f"{d}-other").mkdir()
        (Path(f"{d}-other") / "leak.md").write_text("l\n")
        (d / "real").mkdir()
        (d / "real" / "x.md").write_text("x\n")
        (d / "sub").symlink_to("real")
        r = put_report(call, repo, run, good_report(files=[str(listed(d))]))
        assert (r.code, r.reason) == (2, code)
        assert not (d / "report.json").exists()

    def test_a_report_written_past_put_that_breaks_the_shape_fails_the_attempt(self, call, repo, vault):
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run))
        (d / "report.json").write_text(json.dumps(good_report(outcome="MAYBE")))
        got = verdict(call, repo, run, "a")
        assert (got.fields()["verdict"], got.fields()["reason"]) == ("failed", "outcome-unknown")
        assert "reportsha" in log(vault, "attempt-verdict")[-1]["data"]


class TestEvidenceBacksSuccess:
    def started(self, call, repo, require="DONE=committed+clean"):
        """A step requiring committed and clean; returns (run, attempt dir, run root, base sha, new sha)."""
        base = git(repo, "rev-parse", "HEAD")
        (repo / "new.txt").write_text("n\n")
        git(repo, "add", "new.txt")
        git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "new")
        sha = git(repo, "rev-parse", "HEAD")
        run = open_run(call, repo)
        d = attempt_of(begin(call, repo, run, require=require))
        return run, d, d.parents[3], base, sha

    def claim(self, repo, root, d, name, *extra, git_fn=evidence._git):
        rc = evidence.main(
            [
                name,
                "--repo",
                str(repo),
                "--branch",
                "work",
                "--run-dir",
                str(root),
                "--out",
                str(d / "evidence" / f"{name}.json"),
                *extra,
            ],
            git=git_fn,
        )
        return rc

    def both(self, repo, root, d, base, sha):
        self.claim(repo, root, d, "committed", "--base", base, "--sha", sha)
        self.claim(repo, root, d, "clean")

    def judged(self, call, repo, vault, run, evidence_names=("committed", "clean"), **over):
        assert put_report(call, repo, run, good_report(evidence=list(evidence_names), **over)).code == 0
        got = verdict(call, repo, run, "a")
        return got.fields()["verdict"], got.fields()["reason"]

    def test_a_success_report_with_script_made_evidence_for_every_required_claim_is_valid(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo)
        self.both(repo, root, d, base, sha)
        assert self.judged(call, repo, vault, run)[0] == "valid"

    def test_a_clean_claim_the_script_found_false_fails_the_attempt(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo)
        (repo / "stray.txt").write_text("s\n")
        self.both(repo, root, d, base, sha)
        assert json.loads((d / "evidence" / "clean.json").read_text())["ok"] is False
        assert self.judged(call, repo, vault, run) == ("failed", "evidence-contradicts-report")

    def test_a_commit_made_after_the_evidence_fails_the_attempt(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo)
        self.both(repo, root, d, base, sha)
        (repo / "later.txt").write_text("l\n")
        git(repo, "add", "later.txt")
        git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "later")
        assert self.judged(call, repo, vault, run) == ("failed", "evidence-contradicts-report")

    def test_a_required_claim_left_out_of_the_report_fails_the_attempt(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo)
        self.both(repo, root, d, base, sha)
        assert self.judged(call, repo, vault, run, evidence_names=("committed",)) == ("failed", "evidence-missing")

    def test_a_listed_claim_with_no_evidence_file_fails_the_attempt(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo)
        self.claim(repo, root, d, "clean")
        assert self.judged(call, repo, vault, run) == ("failed", "evidence-missing")

    def test_an_evidence_file_the_script_did_not_write_fails_the_attempt(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo)
        self.both(repo, root, d, base, sha)
        (d / "evidence" / "clean.json").write_text('{"claim": "clean", "ok": true}')
        assert self.judged(call, repo, vault, run) == ("failed", "evidence-missing")

    def test_a_non_success_outcome_listing_a_claim_the_script_found_false_fails_the_attempt(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo)
        (repo / "stray.txt").write_text("s\n")
        self.claim(repo, root, d, "clean")
        assert json.loads((d / "evidence" / "clean.json").read_text())["ok"] is False
        assert self.judged(call, repo, vault, run, evidence_names=("clean",), outcome="BLOCKED") == (
            "failed",
            "evidence-contradicts-report",
        )

    @pytest.mark.parametrize("kind", ["repo", "branch"])
    def test_evidence_taken_for_another_repository_or_branch_fails_the_attempt(self, call, repo, vault, tmp_path, kind):
        run, d, root, base, sha = self.started(call, repo, require="DONE=clean")
        if kind == "repo":
            other = tmp_path / "clone"
            git(tmp_path, "clone", "-q", str(repo), str(other))
            self.claim(other, root, d, "clean")
        else:
            self.claim(repo, root, d, "clean", "--branch", "elsewhere")
        assert json.loads((d / "evidence" / "clean.json").read_text())["ok"] is True
        assert self.judged(call, repo, vault, run, evidence_names=("clean",)) == (
            "failed",
            "evidence-contradicts-report",
        )

    def reading(self, bare):
        def wrapper(args, cwd):
            if args[0] == "ls-remote":
                args = [args[0], str(bare), *args[2:]]
            return evidence._git(args, cwd)

        return wrapper

    def pushed_setup(self, call, repo, tmp_path):
        remote = tmp_path / "remote.git"
        git(tmp_path, "init", "-q", "--bare", str(remote))
        git(repo, "remote", "add", "origin", "https://example.invalid/remote.git")
        git(repo, "config", "branch.work.remote", "origin")
        run, d, root, base, sha = self.started(call, repo, require="DONE=pushed")
        git(repo, "push", "-q", str(remote), "work")
        self.claim(repo, root, d, "pushed", "--attempts", "1", git_fn=self.reading(remote))
        return run

    def test_a_pushed_claim_at_the_checkout_head_is_valid(self, call, repo, vault, tmp_path):
        run = self.pushed_setup(call, repo, tmp_path)
        assert self.judged(call, repo, vault, run, evidence_names=("pushed",)) == ("valid", "report-present")

    def test_a_pushed_claim_taken_before_a_later_commit_fails_the_attempt(self, call, repo, vault, tmp_path):
        run = self.pushed_setup(call, repo, tmp_path)
        (repo / "later.txt").write_text("l\n")
        git(repo, "add", "later.txt")
        git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "later")
        assert self.judged(call, repo, vault, run, evidence_names=("pushed",)) == (
            "failed",
            "evidence-contradicts-report",
        )

    def test_an_evidence_file_with_a_value_the_checker_cannot_resolve_fails_the_attempt(self, call, repo, vault):
        run, d, root, base, sha = self.started(call, repo, require="DONE=clean")
        self.claim(repo, root, d, "clean")
        path = d / "evidence" / "clean.json"
        body = json.loads(path.read_text())
        body["repo"] = "x\x00y"
        path.write_text(json.dumps(body))
        assert self.judged(call, repo, vault, run, evidence_names=("clean",)) == ("failed", "report-unreadable")

    def begin_allowing(self, call, repo, *allowed):
        base = git(repo, "rev-parse", "HEAD")
        run = open_run(call, repo)
        extra = [arg for entry in allowed for arg in ("--clean-allow", entry)]
        r = call(
            "begin",
            "--run",
            run,
            "--step",
            "build",
            "--branches",
            "a",
            "--outcomes",
            "DONE,BLOCKED",
            "--success",
            "DONE",
            "--require",
            "DONE=clean",
            *extra,
            repo=repo,
        )
        assert r.code == 0, r.err
        d = attempt_of(r)
        return run, d, d.parents[3], base

    @pytest.mark.parametrize(
        "step_allows, taken_with, expected",
        [
            ([], [], ("valid", "report-present")),
            (["notes/"], ["notes/"], ("valid", "report-present")),
            (["notes/"], ["notes/a.md", "notes/sub/"], ("valid", "report-present")),
            (["a.txt"], ["a.txt"], ("valid", "report-present")),
            ([], ["notes/"], ("failed", "clean-allow-too-wide")),
            (["notes/"], ["docs/"], ("failed", "clean-allow-too-wide")),
            (["notes/"], ["notes"], ("failed", "clean-allow-too-wide")),
            (["a.txt"], ["a.txt", "b.txt"], ("failed", "clean-allow-too-wide")),
            (["a.txt"], ["a.txt2"], ("failed", "clean-allow-too-wide")),
            (["notes/"], ["notes/a.md", "docs/"], ("failed", "clean-allow-too-wide")),
        ],
        ids=lambda v: "-".join(v) if isinstance(v, list) and v else ("none" if isinstance(v, list) else ""),
    )
    def test_clean_evidence_is_held_to_the_allow_list_the_step_permits(
        self, call, repo, vault, step_allows, taken_with, expected
    ):
        run, d, root, base = self.begin_allowing(call, repo, *step_allows)
        extra = [arg for entry in taken_with for arg in ("--allow", entry)]
        self.claim(repo, root, d, "clean", *extra)
        assert self.judged(call, repo, vault, run, evidence_names=("clean",)) == expected

    def test_begin_records_the_clean_allow_list_in_step_json_and_leaves_the_key_out_when_none_is_given(
        self, call, repo
    ):
        run, d, root, base = self.begin_allowing(call, repo, "notes/", "a.txt", "notes/")
        assert json.loads((d.parents[1] / "step.json").read_text())["clean_allow"] == ["notes/", "a.txt"]
        plain = open_run(call, repo)
        d2 = attempt_of(begin(call, repo, plain))
        assert "clean_allow" not in json.loads((d2.parents[1] / "step.json").read_text())

    @pytest.mark.parametrize("edit", ["drop-the-allow-key", "allow-not-a-list"])
    def test_clean_evidence_without_a_usable_allow_list_fails_the_attempt(self, call, repo, vault, edit):
        run, d, root, base = self.begin_allowing(call, repo)
        self.claim(repo, root, d, "clean")
        path = d / "evidence" / "clean.json"
        body = json.loads(path.read_text())
        if edit == "drop-the-allow-key":
            del body["allow"]
        else:
            body["allow"] = "notes/"
        path.write_text(json.dumps(body))
        assert self.judged(call, repo, vault, run, evidence_names=("clean",)) == ("failed", "evidence-missing")

    def test_an_evidence_folder_replaced_by_a_symlink_to_a_passing_claim_is_refused_at_check(
        self, call, repo, vault, tmp_path
    ):
        run, d, root, base = self.begin_allowing(call, repo)
        self.claim(repo, root, d, "clean")
        assert put_report(call, repo, run, good_report(evidence=["clean"])).code == 0
        elsewhere = tmp_path / "elsewhere"
        (d / "evidence").rename(elsewhere)
        (d / "evidence").symlink_to(elsewhere)
        assert json.loads((elsewhere / "clean.json").read_text())["ok"] is True
        r = call("check", "--run", run, "--branch", "a", "--attempt", "1", "--context", "returned", repo=repo)
        assert (r.code, r.reason) == (2, "symlink")
        assert not log(vault, "attempt-verdict")

    def test_retry_refuses_a_symlink_anywhere_under_the_run_root(self, call, repo, tmp_path):
        run, d, root, base = self.begin_allowing(call, repo)
        verdict(call, repo, run, "a")
        (root / "steps" / "stray").symlink_to(tmp_path)
        r = call("retry", "--run", run, "--branch", "a", repo=repo)
        assert (r.code, r.reason) == (2, "symlink")
        (root / "steps" / "stray").unlink()
        assert call("retry", "--run", run, "--branch", "a", repo=repo).code == 0


@pytest.fixture
def hang_guard():
    """Fails the test, rather than hanging the suite, when a read blocks on a FIFO."""
    import signal

    def fire(signum, frame):
        raise AssertionError("the read blocked")

    previous = signal.signal(signal.SIGALRM, fire)
    signal.alarm(5)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, previous)


def test_read_regular_text_returns_the_text_of_a_regular_file(tmp_path):
    target = tmp_path / "f.json"
    target.write_text("héllo", encoding="utf-8")

    assert run_dir.read_regular_text(target) == "héllo"


@pytest.mark.parametrize("kind", ["symlink-to-a-regular-file", "directory", "fifo"])
def test_read_regular_text_refuses_a_file_that_is_not_a_plain_regular_file(kind, tmp_path, hang_guard):
    path = tmp_path / "f.json"
    if kind == "symlink-to-a-regular-file":
        (tmp_path / "real.json").write_text("{}")
        path.symlink_to(tmp_path / "real.json")
    elif kind == "directory":
        path.mkdir()
    else:
        os.mkfifo(path)

    with pytest.raises(OSError):
        run_dir.read_regular_text(path)


def test_read_regular_text_does_not_block_on_a_file_swapped_for_a_fifo_after_it_was_checked(
    tmp_path, monkeypatch, hang_guard
):
    path = tmp_path / "f.json"
    path.write_text("{}")
    real_lstat = os.lstat

    def lstat_then_swap(target, *args, **kwargs):
        done = real_lstat(target, *args, **kwargs)
        if str(target) == str(path) and path.exists() and not path.is_symlink() and path.is_file():
            path.unlink()
            os.mkfifo(path)
        return done

    monkeypatch.setattr(os, "lstat", lstat_then_swap)

    with contextlib.suppress(OSError):
        run_dir.read_regular_text(path)


@pytest.mark.parametrize(
    "ritual, step, name",
    [
        ("slice", "recheck", "prepare-result.json"),
        ("slice", "rebuild", "prepare-result.json"),
        ("slice", "create", "create-result.json"),
        ("plan", "recheck", "recheck-result.json"),
        ("plan", "rebuild", "rebuild-result.json"),
    ],
)
def test_only_the_slice_ritual_stores_its_recheck_and_rebuild_results_in_the_prepare_file(ritual, step, name):
    assert run_dir.result_file(step, ritual) == name
