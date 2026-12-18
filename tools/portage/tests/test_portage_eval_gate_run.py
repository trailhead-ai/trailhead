"""What `portage eval-gate run` adds around the eval core: its refusals, the plan and state checks,
the corpus states it records without running, and results bound to the planned head.

Every test drives the real ``dispatch.main(["eval-gate", "run", ...])`` against the fake runner of
``_eval_runner_fake``; it never touches the real ``claude``. The core's own behaviour is tested
in ``test_portage_eval_core.py``.
"""

from __future__ import annotations

import json
import os
import shutil

import pytest

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)
from _portage_cli import contained_tempdir  # noqa: F401  (autouse fixture)

from _eval_runner_fake import ERR, FAIL, PASS, Env, _result
from portage.cli import dispatch
from portage.eval_gate.run import RunRefused, check_state


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    e.plan()
    yield e
    shutil.rmtree(e.root, ignore_errors=True)


class TestRefusals:
    def test_case_absent_from_plan(self, env):
        env.fake(_result([PASS] * 3))
        assert env.run("nope") == 2
        assert not env.started

    def test_case_name_shape_is_revalidated(self, env):
        env.cases[0]["case"] = "../evil"
        env.plan()
        env.fake(_result([PASS] * 3))
        assert env.run("../evil") == 2
        assert not env.started
        assert not (env.state / "results").exists()

    def test_symlinked_state_dir(self, env, capsys):
        link = env.tmp / "link"
        link.symlink_to(env.state)
        env.fake(_result([PASS] * 3))
        assert dispatch.main(["eval-gate", "run", "--state", str(link), "--case", "c1"]) == 2
        assert "is a symlink" in capsys.readouterr().err
        assert not env.started

    def test_group_readable_state_dir(self, env):
        env.state.chmod(0o750)
        env.fake(_result([PASS] * 3))
        assert env.run() == 2
        assert not env.started

    def test_foreign_owned_state_dir(self, env):
        env.mp.setattr(os, "geteuid", lambda: os.stat(env.state).st_uid + 1)
        env.fake(_result([PASS] * 3))
        assert env.run() == 2
        assert not env.started

    def test_plugin_root_escaping_the_repo(self, env):
        env.cases[0]["plugin_root"] = "../outside"
        env.plan()
        env.fake(_result([PASS] * 3))
        assert env.run() == 2
        assert not env.started

    def test_timeout_above_the_ceiling(self, env):
        env.fake(_result([PASS] * 3))
        assert env.run("c1", "--timeout-seconds", "601") == 2
        assert not env.started


class TestCorpusNewOnBranch:
    def test_a_case_of_a_corpus_new_on_the_branch_is_not_run_and_starts_no_runner(self, env):
        env.cases[0]["new_runner_grants"] = True
        env.plan()
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        r = env.result()
        assert (r["verdict"], r["reason"], r["errored"]) == ("not-run", "corpus-new-on-branch", 3)
        assert env.calls == []
        assert not (env.state / "canary.json").exists()

    def test_a_case_of_a_reviewed_corpus_still_runs(self, env):
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        assert env.result()["verdict"] == "pass"


class TestCorpusPaused:
    def test_a_case_of_a_paused_corpus_is_not_run_and_starts_no_runner(self, env):
        env.cases[0]["paused"] = True
        env.plan()
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        r = env.result()
        assert (r["verdict"], r["reason"], r["errored"]) == ("not-run", "corpus-paused", 3)
        assert env.calls == [] and not env.started
        assert not (env.state / "canary.json").exists()

    def test_a_case_of_a_corpus_that_is_not_paused_still_runs(self, env):
        env.cases[0]["paused"] = False
        env.plan()
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        assert env.result()["verdict"] == "pass"


class TestUnexpectedErrors:
    def test_a_crash_inside_the_run_records_runner_error_and_exits_non_zero(self, env, monkeypatch, capsys):
        from portage.eval_gate import run as gate_run

        def boom(state):
            raise RuntimeError("kaboom")

        monkeypatch.setattr(gate_run, "read_cached_canary", boom)
        env.fake(_result([PASS] * 3))
        assert env.run() == 1
        r = env.result()
        assert (r["verdict"], r["reason"], r["errored"]) == ("not-run", "runner-error", 3)
        assert "Traceback" not in capsys.readouterr().err

    def test_a_refusal_is_still_exit_2_and_records_nothing(self, env):
        assert env.run("nope") == 2
        assert not (env.state / "results").exists()


class TestCheckState:
    """`check_state` — the shared guard every state-directory reader goes through."""

    def _dir(self, tmp_path, mode):
        d = tmp_path / "st"
        d.mkdir()
        os.chmod(d, mode)
        return d

    def test_a_private_caller_owned_directory_passes(self, tmp_path):
        assert check_state(self._dir(tmp_path, 0o700)) is None

    @pytest.mark.parametrize("mode", [0o777, 0o770, 0o750, 0o707, 0o755])
    def test_a_directory_that_others_can_write_or_read_is_refused(self, tmp_path, mode):
        with pytest.raises(RunRefused, match="0700"):
            check_state(self._dir(tmp_path, mode))

    def test_a_symlink_is_refused(self, tmp_path):
        real = self._dir(tmp_path, 0o700)
        link = tmp_path / "link"
        link.symlink_to(real)
        with pytest.raises(RunRefused, match="symlink"):
            check_state(link)

    def test_a_file_is_refused(self, tmp_path):
        f = tmp_path / "f"
        f.write_text("x")
        with pytest.raises(RunRefused, match="not a directory"):
            check_state(f)

    def test_a_missing_path_is_refused(self, tmp_path):
        with pytest.raises(RunRefused, match="unusable"):
            check_state(tmp_path / "nope")

    def test_a_directory_owned_by_another_user_is_refused(self, tmp_path, monkeypatch):
        d = self._dir(tmp_path, 0o700)
        monkeypatch.setattr(os, "geteuid", lambda: os.stat(d).st_uid + 1)
        with pytest.raises(RunRefused, match="another user"):
            check_state(d)


class TestResultsBindToThePlannedHead:
    def _refused(self, env):
        assert env.run() == 0
        r = env.result()
        assert (r["verdict"], r["reason"], r["cached"]) == ("not-run", "head-moved", False)
        assert not env.started

    def test_a_commit_after_the_plan_is_refused_before_any_runner_starts(self, env):
        env.fake(pool=_result([PASS] * 12, costUsd=0.1), code=0)
        (env.repo / "later.txt").write_text("more\n")
        env.commit()
        self._refused(env)

    def test_an_uncommitted_edit_to_a_tracked_file_is_refused(self, env):
        (env.repo / "tracked.txt").write_text("one\n")
        env.plan()
        env.fake(pool=_result([PASS] * 12, costUsd=0.1), code=0)
        (env.repo / "tracked.txt").write_text("two\n")
        self._refused(env)

    def test_an_untracked_file_does_not_move_the_head(self, env):
        env.fake(pool=_result([PASS] * 12, costUsd=0.1), code=0)
        (env.repo / "scratch.txt").write_text("untracked\n")
        assert env.run() == 0
        assert env.result()["verdict"] == "pass"
        assert env.started

    def test_a_plan_without_a_head_is_refused(self, env):
        env.fake(pool=_result([PASS] * 12, costUsd=0.1), code=0)
        doc = json.loads((env.state / "plan.json").read_text())
        del doc["head"]
        (env.state / "plan.json").write_text(json.dumps(doc))
        self._refused(env)

    def test_a_repo_that_is_not_a_git_work_tree_is_refused(self, env):
        env.fake(pool=_result([PASS] * 12, costUsd=0.1), code=0)
        doc = json.loads((env.state / "plan.json").read_text())
        doc["repo"] = str(env.tmp / "elsewhere")
        (env.state / "plan.json").write_text(json.dumps(doc))
        self._refused(env)


class TestEnvIsolation:
    def test_an_operator_cache_override_in_the_shell_does_not_reach_the_runs(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PORTAGE_CACHE_DIR", str(tmp_path / "operators-real-cache"))
        e = Env(tmp_path, monkeypatch)
        try:
            e.plan()
            e.fake(pool=_result([PASS] * 12, costUsd=0.1), code=0)
            assert e.run() == 0
            assert e.result()["verdict"] == "pass"
            assert not (tmp_path / "operators-real-cache").exists()
        finally:
            shutil.rmtree(e.root, ignore_errors=True)


HALF = dict(FAIL, score=0.5)


class TestCaseRemovedOnBranch:
    def test_a_removed_case_starts_no_runner(self, env):
        env.cases[0]["case_removed"] = True
        env.plan()
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        r = env.result()
        assert (r["verdict"], r["reason"], r["errored"]) == ("not-run", "case-removed-on-branch", 3)
        assert env.calls == []


class TestGateTempDirOrder:
    def _long_cache(self, env):
        cache = env.root / ("c" * 40)
        env.mp.setenv("XDG_CACHE_HOME", str(cache))
        return cache

    def test_a_group_writable_base_that_is_also_too_long_is_a_runner_error(self, env):
        base = self._long_cache(env) / "pegt"
        base.mkdir(parents=True, mode=0o700)
        base.chmod(0o770)
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        r = env.result()
        assert (r["verdict"], r["reason"]) == ("not-run", "runner-error")
        assert not env.started

    def test_a_symlinked_base_that_is_also_too_long_is_a_runner_error(self, env):
        base = self._long_cache(env) / "pegt"
        base.parent.mkdir(parents=True)
        real = env.root / "real"
        real.mkdir(mode=0o700)
        base.symlink_to(real)
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        r = env.result()
        assert (r["verdict"], r["reason"]) == ("not-run", "runner-error")
        assert not env.started

    def test_a_valid_base_that_is_too_long_is_still_sandbox_unwritable(self, env):
        self._long_cache(env)
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        r = env.result()
        assert (r["verdict"], r["reason"]) == ("not-run", "runner-sandbox-unwritable")
        assert not env.started


class TestGateResultFiles:
    def test_a_gate_run_writes_no_score_but_the_three_timing_fields_into_the_result_file(self, env):
        env.fake(pool=_result([PASS, HALF, PASS], costUsd=0.1))
        assert env.run() == 0
        runs = env.result()["runs"]
        assert len(runs) == 3
        assert all(set(r) == {"passed", "errored", "graders", "duration_seconds", "cost_usd",
                              "judge_cost_usd"} for r in runs)

    def test_the_cached_canary_carries_no_score_either(self, env):
        env.fake(pool=_result([PASS, PASS, PASS], costUsd=0.1))
        env.run()
        canary = json.loads((env.state / "canary.json").read_text())
        assert canary["runs"] and all("score" not in r for r in canary["runs"])

    @pytest.mark.parametrize("name,kw", [
        ("pass", dict(pool=_result([PASS] * 3))),
        ("fail", dict(pool=_result([HALF] * 3), code=1)),
        ("errored", dict(pool=_result([PASS, ERR, ERR]), code=1)),
        ("garbage", dict(doc="garbage", code=1)),
        ("timeout", dict(pool=_result([PASS]), sleep=30)),
        ("cost-cap", dict(pool=_result([PASS, HALF, PASS], partial=True, partialReason="cost_ceiling"),
                          code=2)),
        ("sandbox", dict(canary=_result([HALF]))),
        ("missing", dict(doc=None, code=1)),
    ])
    def test_every_failure_mode_reports_only_the_gates_reason_codes(self, env, name, kw):
        codes = {"harness-has-no-eval-runner", "runner-missing", "timeout", "cost-cap", "runner-error",
                 "runs-errored", "runner-sandbox-unwritable", "case-removed-on-branch",
                 "corpus-new-on-branch", "head-moved"}
        env.fake(**kw)
        argv = [] if name != "timeout" else ["--timeout-seconds", "1"]
        assert env.run("c1", *argv) == 0
        assert env.result()["reason"] in codes | {None}
        assert env.result()["verdict"] in {"pass", "fail", "not-run"}
