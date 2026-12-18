"""The eval core, as the ``portage eval`` worker drives it: scoring and batched deciding, runner
failures, the child's environment, argv and temp dir, the sandbox-write canary and the
``PORTAGE_EVAL_RUNNER`` override, all against the fake ``claude`` of ``_eval_runner_fake``; and the
gate's result files staying score-free and within the gate's reason vocabulary."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)
from _portage_cli import contained_tempdir  # noqa: F401  (autouse fixture)

from portage.eval_core import TmpBaseRefused, TmpPathTooLong, canary, decide_case, execute, run_canary
from trailhead.harness import ClaudeCodeHarness, Harness
from trailhead.harness.base import EvalRunner
from _eval_runner_fake import ERR, FAIL, PASS, RUNNER, Env, _fixture, _result

REPO_ROOT = Path(__file__).resolve().parents[3]
HALF = dict(FAIL, score=0.5)


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    e.plan()
    yield e
    shutil.rmtree(e.root, ignore_errors=True)


def _no_override(_env):
    return None


def _no_pin(runner, _override):
    return runner


def _call(e, runs=3, pass_at=2, **over):
    kw = dict(
        plugin_dir=e.repo / "plugins" / "p", case="c1", runs=runs, pass_at=pass_at,
        runner=RUNNER, output_dir=e.state / "runs", timeout_seconds=60, work_dir=e.state,
        execute=execute, resolve_runner=_no_override, pin=_no_pin, env=dict(os.environ))
    kw.update(over)
    return decide_case(**kw)


def _asked(env):
    return [int(env.asked(c, "--runs")) for c in env.case_calls]


class TestBatchedDeciding:
    def test_two_full_marks_of_three_pass_after_one_batch_and_report_scores(self, env):
        env.fake(pool=_result([PASS, PASS, PASS], costUsd=0.1))
        result = _call(env)
        assert (result["verdict"], result["reason"]) == ("pass", None)
        assert _asked(env) == [2]
        assert [r["score"] for r in result["runs"]] == [1, 1]

    def test_a_half_score_needs_a_second_batch_and_the_pass_comes_after_it(self, env):
        env.fake(pool=_result([PASS, HALF, PASS], costUsd=0.1))
        result = _call(env)
        assert (result["verdict"], result["passed"], result["failed"]) == ("pass", 2, 1)
        assert _asked(env) == [2, 1]
        assert [r["score"] for r in result["runs"]] == [1, 0.5, 1]

    def test_two_half_scores_fail_after_the_first_batch(self, env):
        env.fake(pool=_result([HALF, HALF, PASS], costUsd=0.1))
        result = _call(env)
        assert (result["verdict"], result["failed"]) == ("fail", 2)
        assert _asked(env) == [2]
        assert [r["score"] for r in result["runs"]] == [0.5, 0.5]

    def test_each_run_carries_its_graders_names_and_pass_flags(self, env):
        env.fake(pool=_result([PASS, HALF, ERR], costUsd=0.1))
        run = _call(env)["runs"][1]
        assert run["graders"] == [{"name": "no-change-history", "passed": True},
                                  {"name": "original-figure-kept", "passed": True},
                                  {"name": "task-created", "passed": False},
                                  {"name": "task-names-record-and-decider", "passed": False}]

    def test_five_runs_with_pass_at_three_decide_on_that_bar(self, env):
        env.fake(pool=_result([PASS] * 5))
        result = _call(env, runs=5, pass_at=3)
        assert (result["verdict"], result["passed"]) == ("pass", 3)
        assert _asked(env) == [3]

    def test_five_runs_with_pass_at_three_fail_only_once_three_have_failed(self, env):
        env.fake(pool=_result([PASS, PASS, HALF, HALF, HALF], costUsd=0.1))
        result = _call(env, runs=5, pass_at=3)
        assert (result["verdict"], result["passed"], result["failed"]) == ("fail", 2, 3)
        assert _asked(env) == [3, 1, 1]


def _timed(duration=128, cost=0.5, judge=0.02, **over):
    return dict(PASS, durationSeconds=duration, costUsd=cost, judgeCostUsd=judge, **over)


def _timing(run):
    return (run["duration_seconds"], run["cost_usd"], run["judge_cost_usd"])


class TestRunTimingFields:
    def test_each_run_carries_its_own_duration_cost_and_judge_cost(self, env):
        env.fake(pool=_result([_timed(212.5, 0.41, 0.02), _timed(90, 0.3, 0.01), PASS]))
        runs = _call(env)["runs"]
        assert [_timing(r) for r in runs] == [(212.5, 0.41, 0.02), (90, 0.3, 0.01)]

    @pytest.mark.parametrize("key,field,value,expect", [
        ("durationSeconds", "duration_seconds", "212", None),
        ("durationSeconds", "duration_seconds", -1, None),
        ("durationSeconds", "duration_seconds", float("nan"), None),
        ("durationSeconds", "duration_seconds", True, None),
        ("durationSeconds", "duration_seconds", 3600, 3600),
        ("durationSeconds", "duration_seconds", 3601, None),
        ("costUsd", "cost_usd", "0.4", None),
        ("costUsd", "cost_usd", -0.01, None),
        ("costUsd", "cost_usd", float("nan"), None),
        ("costUsd", "cost_usd", False, None),
        ("costUsd", "cost_usd", 100, 100),
        ("costUsd", "cost_usd", 101, None),
        ("judgeCostUsd", "judge_cost_usd", "0.1", None),
        ("judgeCostUsd", "judge_cost_usd", -1, None),
        ("judgeCostUsd", "judge_cost_usd", True, None),
        ("judgeCostUsd", "judge_cost_usd", 100, 100),
        ("judgeCostUsd", "judge_cost_usd", 101, None),
    ])
    def test_a_bad_value_nulls_that_field_alone_and_leaves_the_verdict(self, env, key, field,
                                                                       value, expect):
        base = _timed(212.5, 0.41, 0.02)
        env.fake(pool=_result([dict(base, **{key: value}), base, PASS]))
        result = _call(env)
        assert (result["verdict"], result["passed"]) == ("pass", 2)
        run = result["runs"][0]
        want = {"duration_seconds": 212.5, "cost_usd": 0.41, "judge_cost_usd": 0.02}
        want[field] = expect
        assert {f: run[f] for f in want} == want

    def test_a_missing_key_is_null_for_that_field_only(self, env):
        run = _timed(10, 0.2, 0.03)
        del run["costUsd"]
        env.fake(pool=_result([run, _timed(), PASS]))
        assert _timing(_call(env)["runs"][0]) == (10, None, 0.03)

    def test_a_case_decided_across_two_batches_keeps_each_runs_numbers_in_order(self, env):
        env.fake(pool=_result([_timed(1, 0.1, 0.01), HALF | {"durationSeconds": 2, "costUsd": 0.2,
                                                                "judgeCostUsd": 0.02},
                               _timed(3, 0.3, 0.03)], costUsd=0.1))
        result = _call(env)
        assert _asked(env) == [2, 1]
        assert [_timing(r) for r in result["runs"]] == [(1, 0.1, 0.01), (2, 0.2, 0.02),
                                                        (3, 0.3, 0.03)]

    def test_a_requested_run_the_runner_never_returned_is_null_for_all_three(self, env):
        env.fake(pool=_result([_timed(7, 0.1, 0.01)]))
        runs = _call(env)["runs"]
        assert [_timing(r) for r in runs] == [(7, 0.1, 0.01), (None, None, None)]
        assert runs[1]["errored"] is True

    def test_a_canary_the_runner_never_returned_a_run_for_is_null_for_all_three(self, env):
        env.fake(canary="garbage", canary_code=1)
        result = run_canary(work_dir=env.state, timeout_seconds=60, execute=execute,
                            resolve_runner=_no_override, pin=_no_pin, env=dict(os.environ))
        assert [_timing(r) for r in result["runs"]] == [(None, None, None)]

    def test_a_canary_run_carries_its_numbers(self, env):
        env.fake(canary=_result([_timed(3, 0.05, 0.001)]))
        result = run_canary(work_dir=env.state, timeout_seconds=60, execute=execute,
                            resolve_runner=_no_override, pin=_no_pin, env=dict(os.environ))
        assert [_timing(r) for r in result["runs"]] == [(3, 0.05, 0.001)]

    def test_a_runner_killed_at_the_budget_has_null_for_every_run_even_if_it_wrote_a_file(self, env):
        env.fake(pool=_result([_timed(5, 0.1, 0.01)] * 3), sleep=30)
        result = _call(env, timeout_seconds=1)
        assert result["runs"]
        assert [_timing(r) for r in result["runs"]] == [(None, None, None)] * len(result["runs"])

    def test_a_later_batch_killed_at_the_budget_keeps_the_earlier_batchs_numbers(self, env):
        env.fake(pool=_result([_timed(1, 0.1, 0.01), HALF | {"durationSeconds": 2, "costUsd": 0.2,
                                                                "judgeCostUsd": 0.02},
                               _timed(3, 0.3, 0.03)], costUsd=0.1))
        calls = []

        def kill_the_second_batch(runner, cwd, timeout):
            code, killed, missing = execute(runner, cwd, timeout)
            calls.append(None)
            return (None, True, missing) if len(calls) == 3 else (code, killed, missing)

        result = _call(env, execute=kill_the_second_batch)
        assert _asked(env) == [2, 1]
        assert [_timing(r) for r in result["runs"]] == [(1, 0.1, 0.01), (2, 0.2, 0.02),
                                                        (None, None, None)]


class TestFailedRunTraces:
    """A run's trace lives in the runner's temp directory, which is removed when the call ends;
    a run that did not pass keeps a copy beside the case's results, numbered by run."""

    def _traces(self, env):
        d = env.state / "runs" / "c1" / "traces"
        return {p.name: p.read_text() for p in sorted(d.iterdir())} if d.is_dir() else {}

    def test_a_failed_runs_trace_is_kept_after_the_runner_temp_dir_is_gone(self, env):
        traced = dict(HALF, tracePath="TRACE")
        env.fake(pool=_result([dict(PASS, tracePath="TRACE"), traced, traced], costUsd=0.1))
        result = _call(env)
        assert result["verdict"] == "fail"
        assert self._traces(env) == {"run-2.jsonl": "trace of run 2\n",
                                     "run-3.jsonl": "trace of run 3\n"}

    def test_a_trace_path_outside_the_runner_temp_dir_is_not_copied(self, env):
        outside = env.tmp / "secret.txt"
        outside.write_text("not a trace")
        bad = dict(HALF, tracePath=str(outside))
        env.fake(pool=_result([bad, bad, bad], costUsd=0.1))
        r = _call(env)
        assert r["verdict"] == "fail", r
        assert self._traces(env) == {}


class TestInjection:
    def test_the_injected_executor_runs_the_canary_and_every_batch(self, env):
        env.fake(pool=_result([PASS, HALF, PASS], costUsd=0.1))
        seen = []

        def counting(runner, cwd, timeout):
            seen.append(Path(cwd))
            return execute(runner, cwd, timeout)

        _call(env, execute=counting)
        assert seen == [env.state] * 3

    def test_the_injected_resolution_pins_the_runner_binary(self, env):
        env.fake(pool=_result([PASS, PASS, PASS], costUsd=0.1))
        other = env.bin / "other-claude"
        shutil.copy(env.bin / "claude", other)
        other.chmod(0o755)
        _call(env, resolve_runner=lambda _env: str(other),
              pin=lambda r, o: type(r)(argv=[o, *r.argv[1:]], env=r.env))
        assert env.calls and all(c["argv"][0] == str(other) for c in env.calls)

    def test_a_resolution_that_refuses_starts_nothing_and_is_not_run_runner_missing(self, env):
        env.fake(pool=_result([PASS, PASS, PASS], costUsd=0.1))
        result = _call(env, resolve_runner=lambda _env: False)
        assert (result["verdict"], result["reason"]) == ("not-run", "runner-missing")
        assert not env.started


class TestStrictTmp:
    def _under_tmp(self, env):
        return {**os.environ, "XDG_CACHE_HOME": str(env.root / "c")}

    def test_a_cache_base_under_tmp_refuses_before_any_runner_starts(self, env):
        env.fake(pool=_result([PASS, PASS, PASS], costUsd=0.1))
        with pytest.raises(TmpBaseRefused):
            _call(env, strict_tmp=True, env=self._under_tmp(env))
        assert not env.started

    def test_the_canary_is_refused_too_under_a_tmp_base(self, env):
        env.fake()
        with pytest.raises(TmpBaseRefused):
            run_canary(work_dir=env.state, timeout_seconds=60, strict_tmp=True, execute=execute,
                       resolve_runner=_no_override, pin=_no_pin, env=self._under_tmp(env))
        assert not env.started

    def test_a_refused_base_never_reaches_the_canary_step(self, env):
        env.fake()
        called = []
        with pytest.raises(TmpBaseRefused):
            _call(env, strict_tmp=True, env=self._under_tmp(env),
                  canary=lambda run, timeout: called.append(1) or run(timeout))
        assert not called and not env.started

    def test_without_strict_tmp_a_tmp_base_runs(self, env):
        env.fake(pool=_result([PASS, PASS, PASS], costUsd=0.1))
        result = _call(env, env=self._under_tmp(env))
        assert result["verdict"] == "pass"

    def test_a_per_call_path_over_51_characters_refuses_before_any_runner_starts(self, env):
        env.fake(pool=_result([PASS, PASS, PASS], costUsd=0.1))
        long_base = {**os.environ, "XDG_CACHE_HOME": str(env.root / ("x" * 30))}
        with pytest.raises(TmpPathTooLong):
            _call(env, env=long_base)
        assert not env.started

    def test_the_canary_is_refused_on_a_path_over_51_characters(self, env):
        env.fake()
        long_base = {**os.environ, "XDG_CACHE_HOME": str(env.root / ("x" * 30))}
        with pytest.raises(TmpPathTooLong):
            run_canary(work_dir=env.state, timeout_seconds=60, execute=execute,
                       resolve_runner=_no_override, pin=_no_pin, env=long_base)
        assert not env.started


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


def _verdict(env, runs, code=1, **top):
    top.setdefault("costUsd", 0.1)
    env.fake(pool=_result(runs, **top), code=code)
    r = env.decide()
    return r["verdict"], r["reason"], (r["passed"], r["failed"], r["errored"])


class TestScoredRuns:
    def test_three_of_three_passing_is_pass(self, env):
        assert _verdict(env, [PASS] * 3, code=0) == ("pass", None, (2, 0, 0))

    def test_two_passing_one_failing_is_pass(self, env):
        assert _verdict(env, [PASS, FAIL, PASS]) == ("pass", None, (2, 1, 0))

    def test_one_passing_two_failing_is_fail(self, env):
        assert _verdict(env, [PASS, FAIL, FAIL]) == ("fail", None, (1, 2, 0))

    def test_two_passing_one_errored_is_pass(self, env):
        assert _verdict(env, [PASS, ERR, PASS]) == ("pass", None, (2, 0, 1))

    def test_one_pass_one_fail_one_errored_is_not_run_runs_errored(self, env):
        assert _verdict(env, [PASS, FAIL, ERR]) == ("not-run", "runs-errored", (1, 1, 1))

    def test_zero_passing_two_failing_one_errored_is_fail(self, env):
        assert _verdict(env, [FAIL, FAIL, ERR]) == ("fail", None, (0, 2, 0))

    def test_pass_at_three_with_two_passing_is_fail(self, env):
        env.cases[0]["pass_at"] = 3
        assert _verdict(env, [PASS, PASS, FAIL]) == ("fail", None, (2, 1, 0))

    def test_paid_graders_skipped_counts_as_errored(self, env):
        skipped = dict(PASS, skippedPaidGraders=True)
        assert _verdict(env, [PASS, skipped, skipped]) == ("not-run", "runs-errored", (1, 0, 2))

    def test_runs_missing_from_the_result_count_as_errored(self, env):
        assert _verdict(env, [PASS, FAIL]) == ("not-run", "runs-errored", (1, 1, 1))

    def test_a_decided_fail_survives_a_cost_ceiling_partial(self, env):
        verdict = _verdict(env, [FAIL, FAIL], code=2, partial=True, partialReason="cost_ceiling")
        assert verdict == ("fail", None, (0, 2, 0))

    def test_result_lists_per_run_grader_verdicts(self, env):
        env.fake(pool=_result([PASS, FAIL, ERR], costUsd=0.1), code=1)
        runs = env.decide()["runs"]
        assert [(r["passed"], r["errored"]) for r in runs] == [(True, False), (False, False),
                                                              (False, True)]
        assert runs[1]["graders"] == [{"name": g["name"], "passed": g["passed"]}
                                      for g in FAIL["graders"]]

    def test_keeps_the_runner_json_in_the_output_dir(self, env):
        _verdict(env, [PASS] * 3)
        assert json.loads((env.state / "runs" / "c1.json").read_text())["cases"]


class TestRunnerFailures:
    def test_missing_runner_binary(self, env):
        r = env.decide()
        assert (r["verdict"], r["reason"]) == ("not-run", "runner-missing")

    def test_a_runner_that_cannot_be_executed_is_runner_missing(self, env):
        exe = env.bin / "claude"
        exe.write_text("not a program\n")
        exe.chmod(0o755)
        r = env.decide()
        assert (r["verdict"], r["reason"]) == ("not-run", "runner-missing")


    def test_harness_without_a_hook(self, env):
        class Bare(Harness):
            name = "bare"
            detect = classmethod(lambda cls, e: True)

            def __getattr__(self, n):
                raise AssertionError(n)

        for abstract in Harness.__abstractmethods__:
            setattr(Bare, abstract, lambda self, *a, **k: None)
        Bare.__abstractmethods__ = frozenset()
        result = env.decide(harnesses=[Bare()], env={"HOME": str(env.home)})
        assert (result["verdict"], result["reason"]) == ("not-run", "harness-has-no-eval-runner")

    def test_no_detected_harness_has_no_eval_runner(self, env):
        result = env.decide(harnesses=[], env={"HOME": str(env.home)})
        assert result["reason"] == "harness-has-no-eval-runner"

    def test_timeout_kills_the_runner_and_its_children(self, env):
        env.fake(sleep=60, grandchild=True)
        start = time.monotonic()
        r = env.decide(timeout=2)
        assert time.monotonic() - start < 20
        assert (r["verdict"], r["reason"]) == ("not-run", "timeout")
        pid = int(Path(env.log + ".pid").read_text())
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, 9)
            pytest.fail("grandchild survived the timeout")

    def test_a_decided_fail_is_not_downgraded_when_the_runner_is_killed(self, env):
        env.fake(_result([FAIL, FAIL, ERR]), sleep=60)
        r = env.decide(timeout=2)
        assert (r["verdict"], r["reason"], r["failed"]) == ("fail", None, 2)

    def test_a_stale_result_json_is_not_read_after_a_timeout(self, env):
        (env.state / "runs").mkdir()
        (env.state / "runs" / "c1.json").write_text(json.dumps(_result([PASS] * 3)))
        env.fake(sleep=60)
        r = env.decide(timeout=1)
        assert r["reason"] == "timeout"

    def test_cost_cap_when_nothing_is_decidable(self, env):
        doc = _fixture("partial_cost_ceiling")
        env.fake(doc, code=2)
        r = env.decide()
        assert (r["verdict"], r["reason"], r["errored"]) == ("not-run", "cost-cap", 2)

    def test_a_runner_that_cannot_sign_in_is_not_run_could_not_sign_in(self, env):
        env.fake(_fixture("partial_auth_failed"), code=2)
        r = env.decide()
        assert (r["verdict"], r["reason"]) == ("not-run", "could-not-sign-in")

    def test_a_canary_that_cannot_sign_in_leaves_the_case_not_run_and_starts_no_case(self, env):
        env.fake(_result([PASS] * 3), canary=_fixture("partial_auth_failed"), canary_code=2)
        r = env.decide()
        assert (r["verdict"], r["reason"]) == ("not-run", "could-not-sign-in")
        assert env.case_calls == []

    def test_nonzero_exit_without_json_is_runner_error(self, env):
        env.fake(None, code=1)
        r = env.decide()
        assert r["reason"] == "runner-error"

    def test_nonzero_exit_with_unparseable_json_is_runner_error(self, env):
        env.fake("garbage", code=1)
        r = env.decide()
        assert r["reason"] == "runner-error"

    @pytest.mark.parametrize("name", ["unrunnable_scaffold_exit1", "unrunnable_invalid_model",
                                      "unrunnable_network", "unrunnable_timeout"])
    def test_unrunnable_results_are_runs_errored(self, env, name):
        env.fake(_fixture(name), code=1)
        r = env.decide()
        assert (r["verdict"], r["reason"], r["passed"], r["failed"]) == (
            "not-run", "runs-errored", 0, 0)


class TestChildEnvironment:
    def test_only_allowlisted_variables_reach_the_runner(self, env):
        for k in ("GH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "LORE_STATE_DIR"):
            env.mp.setenv(k, "secret")
        env.mp.setenv("LANG", "en_US.UTF-8")
        env.fake(_result([PASS] * 3))
        env.decide()
        child = env.seen["env"]
        assert set(child) <= {"PATH", "HOME", "USER", "LANG", "TERM", "PWD", "SHLVL", "_",
                              "LC_CTYPE", "TMPDIR",
                              # added by macOS when it execs the runner, not passed by portage
                              "__CF_USER_TEXT_ENCODING"}
        assert child["HOME"] == str(env.home)
        assert child["USER"] == "tester"
        assert child["LANG"] == "en_US.UTF-8"
        for k in ("GH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "LORE_STATE_DIR"):
            assert k not in child


class TestArgv:
    def test_argv_is_built_from_the_plan_and_state(self, env):
        env.fake(_result([PASS] * 3))
        env.decide()
        argv = env.seen["argv"][1:]
        assert argv[:3] == ["plugin", "eval", str(env.repo / "plugins/p")]

        def after(flag):
            return argv[argv.index(flag) + 1]

        assert after("--case") == "c1"
        assert after("--ablation") == "none"
        assert after("--model") == "sonnet"
        assert after("--runs") == "2"
        assert after("-j") == "2"
        assert after("--max-cost-usd") == "2.0"
        assert after("--json") == str(env.state / "runs" / "c1.json")
        assert after("--output-dir") == str(env.state / "runs" / "c1") + "/"
        grants = argv[argv.index("--allow-tools") + 1:]
        assert grants[:2] == ["Read", "Bash(git:*)"] and grants[2].startswith("--")
        for flag in ("--scaffold", "--trust-plugin", "--no-publish"):
            assert flag in argv

    @pytest.mark.parametrize("tier,model", [("merge", "opus"), ("push", "sonnet")])
    def test_the_runner_gets_the_plan_entrys_model_not_its_push_or_merge_model(
            self, env, tier, model):
        env.cases[0].update(
            runs=5, pass_at=4, push_model="haiku-p", merge_model="haiku-m",
            runner={**RUNNER, "model": model, "push_model": "haiku-r"})
        env.fake(pool=_result([PASS, PASS, PASS, FAIL, FAIL], costUsd=0.1))
        env.decide()
        assert [env.asked(c, "--model") for c in env.case_calls] == [model] * len(env.case_calls)

    def test_the_verdict_applies_the_plan_entrys_runs_and_pass_bar(self, env):
        env.cases[0].update(runs=5, pass_at=4)
        env.fake(pool=_result([PASS, PASS, PASS, FAIL, FAIL], costUsd=0.1))
        r = env.decide()
        assert sum(int(env.asked(c, "--runs")) for c in env.case_calls) == 5
        assert (r["verdict"], r["passed"], r["failed"]) == ("fail", 3, 2)

    def test_parallelism_is_capped_at_eight(self, env):
        env.cases[0].update(runs=20, pass_at=10)
        env.fake(_result([PASS] * 10))
        env.decide()
        argv = env.seen["argv"]
        assert argv[argv.index("-j") + 1] == "8"


class TestHarnessSelection:
    def test_the_first_detected_harness_supplies_the_runner(self, env):
        env.fake(_result([PASS] * 3))

        class Stub:
            def __init__(self, tag):
                self.tag = tag
                self.calls = 0

            def eval_runner(self, **kw):
                self.calls += 1
                return EvalRunner(argv=[str(env.bin / "claude"), self.tag], env={})

        first, second = Stub("first"), Stub("second")
        env.decide(harnesses=[first, second], env={"HOME": str(env.home)}, skip_canary=True)
        assert (first.calls, second.calls) == (1, 0)
        assert env.seen["argv"][1] == "first"


    def test_the_default_path_takes_the_first_detected_harness(self, env):
        env.fake(_result([PASS] * 3))
        seen_env = {}

        class Stub:
            def __init__(self, tag):
                self.tag = tag

            def eval_runner(self, **kw):
                return EvalRunner(argv=[str(env.bin / "claude"), self.tag], env={})

        def detect(e):
            seen_env.update(e)
            return [Stub("first"), Stub("second")]

        env.mp.setattr("trailhead.harness.detect_harnesses", detect)
        env.decide(env={"HOME": str(env.home)})
        assert env.seen["argv"][1] == "first"
        assert seen_env == {"HOME": str(env.home)}


def _children(base: Path) -> list[Path]:
    return sorted(base.iterdir()) if base.exists() else []


class TestRunnerTempDir:
    def test_each_call_gets_a_private_dir_under_the_cache_base_and_outside_tmp(self, env):
        env.fake(_result([PASS] * 3))
        env.decide()
        base = env.home / ".cache" / "pegt"
        assert len(env.calls) == 2
        dirs = []
        for call in env.calls:
            d = Path(call["env"]["TMPDIR"])
            assert d.parent == base
            assert (call["tmpdir_exists"], call["tmpdir_mode"]) == (True, 0o700)
            dirs.append(d)
        assert dirs[0] != dirs[1]
        assert (base.stat().st_mode & 0o777) == 0o700

    def test_the_dirs_are_gone_after_the_call(self, env):
        env.fake(_result([PASS] * 3))
        env.decide()
        assert _children(env.home / ".cache" / "pegt") == []

    def test_the_dirs_are_gone_after_a_timeout(self, env):
        env.fake(_result([PASS] * 3), sleep=30)
        env.decide(timeout=1, skip_canary=True)
        assert Path(env.calls[0]["env"]["TMPDIR"]).parent.name == "pegt"
        assert _children(env.home / ".cache" / "pegt") == []

    def test_the_dirs_are_gone_after_the_runner_raises(self, env):
        env.fake(_result([PASS] * 3))
        seen = []

        def boom(runner, state, timeout):
            seen.append(runner.env["TMPDIR"])
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            env.decide(execute=boom, skip_canary=True)
        assert Path(seen[0]).parent.name == "pegt"
        assert _children(env.home / ".cache" / "pegt") == []

    def test_only_the_per_call_dir_is_removed(self, env):
        env.fake(_result([PASS] * 3))
        base = env.home / ".cache" / "pegt"
        base.mkdir(parents=True, mode=0o700)
        (base / "other").mkdir()
        env.decide()
        assert _children(base) == [base / "other"]

    def test_xdg_cache_home_is_honoured(self, env):
        xdg = env.root / "x"
        env.mp.setenv("XDG_CACHE_HOME", str(xdg))
        env.fake(_result([PASS] * 3))
        env.decide()
        assert Path(env.calls[0]["env"]["TMPDIR"]).parent == xdg / "pegt"
        assert not (env.home / ".cache").exists()

    def test_a_relative_xdg_cache_home_falls_back_to_home(self, env):
        env.mp.setenv("XDG_CACHE_HOME", "relative/cache")
        env.fake(_result([PASS] * 3))
        env.decide()
        assert Path(env.calls[0]["env"]["TMPDIR"]).parent == (
            env.home / ".cache" / "pegt")

    def test_an_inherited_tmpdir_never_reaches_the_child(self, env):
        env.fake(_result([PASS] * 3))
        env.decide()
        for call in env.calls:
            assert call["env"]["TMPDIR"] != str(env.tmp / "inherited-tmp")

    def _refused(self, env):
        env.fake(_result([PASS] * 3))
        with pytest.raises(TmpBaseRefused):
            env.decide()
        assert env.calls == [] and not env.started

    def test_a_symlinked_base_is_refused_and_no_runner_starts(self, env):
        base = env.home / ".cache" / "pegt"
        base.parent.mkdir(parents=True)
        real = env.tmp / "real"
        real.mkdir(mode=0o700)
        base.symlink_to(real)
        self._refused(env)

    def test_a_group_writable_base_is_refused_and_no_runner_starts(self, env):
        base = env.home / ".cache" / "pegt"
        base.mkdir(parents=True)
        base.chmod(0o770)
        self._refused(env)

    def test_a_foreign_owned_base_is_refused_and_no_runner_starts(self, env):
        base = env.home / ".cache" / "pegt"
        base.mkdir(parents=True, mode=0o700)
        env.mp.setattr(os, "geteuid", lambda: os.stat(base).st_uid + 1)
        self._refused(env)


class TestRunnerTempDirLength:
    """The runner's sandbox wrote only when the temp path was at most 51 characters."""

    def _cache_of_call_path_length(self, env, n: int) -> Path:
        # per-call path = cache + "/pegt/" + 8 random characters
        cache = env.root
        pad = n - 14 - len(str(cache)) - 1
        cache = cache / ("c" * pad)
        env.mp.setenv("XDG_CACHE_HOME", str(cache))
        assert len(str(cache)) + 14 == n
        return cache

    def test_the_base_is_short_enough_for_a_typical_home(self, env):
        env.fake(_result([PASS] * 3))
        env.decide()
        assert all(len(c["env"]["TMPDIR"]) <= 51 for c in env.calls)
        assert Path(env.calls[0]["env"]["TMPDIR"]).parent == env.home / ".cache" / "pegt"

    def test_a_per_call_path_of_51_characters_runs(self, env):
        self._cache_of_call_path_length(env, 51)
        env.fake(_result([PASS] * 3))
        r = env.decide()
        assert [len(c["env"]["TMPDIR"]) for c in env.calls] == [51, 51]
        assert r["verdict"] == "pass"

    def test_a_per_call_path_of_52_characters_is_refused_and_no_runner_starts(self, env):
        self._cache_of_call_path_length(env, 52)
        env.fake(_result([PASS] * 3))
        with pytest.raises(TmpPathTooLong, match="52 characters") as refused:
            env.decide()
        assert "XDG_CACHE_HOME" in str(refused.value)
        assert env.calls == [] and not env.started


class TestSeamSmoke:
    def test_claude_code_runner_program_resolves_on_runner_path(self, env):  # inert-gate: allow seam smoke
        env.fake(_result([PASS] * 3))
        runner = ClaudeCodeHarness().eval_runner(
            plugin_dir=env.repo, case="c1", runs=3, model="sonnet", allow_tools=["Read"],
            max_cost_usd=1.0, json_path=env.state / "r.json", output_dir=env.state / "o",
            env={"PATH": str(env.bin), "HOME": str(env.home)})
        assert shutil.which(runner.argv[0], path=runner.env["PATH"]) == str(env.bin / "claude")


class TestChildIsReaped:
    def test_an_exception_after_launch_kills_the_runner_process_group(self, env, monkeypatch):
        import subprocess

        env.fake(sleep=60, grandchild=True)
        real_wait = subprocess.Popen.wait
        calls = []

        def interrupted(self, timeout=None):
            if calls or self.args[0] == "git":
                return real_wait(self, timeout)
            calls.append(1)
            for _ in range(100):
                if Path(env.log + ".pid").exists():
                    break
                time.sleep(0.1)
            raise RuntimeError("interrupted")

        monkeypatch.setattr(subprocess.Popen, "wait", interrupted)
        with pytest.raises(RuntimeError, match="interrupted"):
            env.decide(skip_canary=True)
        pid = int(Path(env.log + ".pid").read_text())
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, 9)
            pytest.fail("the runner's process group survived the interrupt")


def _batch(env, runs, **top):
    """A result JSON of one runner call; ``costUsd`` defaults to a small spend under the cap."""
    top.setdefault("costUsd", 0.1)
    return _result(runs, **top)


class TestStopAtAgreement:
    def test_two_passes_decide_pass_in_one_call_asking_two_runs(self, env):
        env.fake(seq=[_batch(env, [PASS, PASS])])
        r = env.decide()
        assert (r["verdict"], r["reason"], r["passed"], r["failed"], r["errored"]) == (
            "pass", None, 2, 0, 0)
        assert len(env.case_calls) == 1
        assert env.asked(env.case_calls[0], "--runs") == "2"
        assert env.asked(env.case_calls[0], "-j") == "2"

    def test_two_fails_decide_fail_in_one_call(self, env):
        env.fake(seq=[_batch(env, [FAIL, FAIL])])
        r = env.decide()
        assert (r["verdict"], r["reason"], r["passed"], r["failed"]) == ("fail", None, 0, 2)
        assert len(env.case_calls) == 1

    def test_a_split_asks_one_more_run_and_its_pass_gives_pass(self, env):
        env.fake(seq=[_batch(env, [PASS, FAIL]), _batch(env, [PASS])])
        r = env.decide()
        assert (r["verdict"], r["reason"], r["passed"], r["failed"], r["errored"]) == (
            "pass", None, 2, 1, 0)
        assert [env.asked(c, "--runs") for c in env.case_calls] == ["2", "1"]
        assert [x["passed"] for x in r["runs"]] == [True, False, True]
        assert set(r) == {"case", "verdict", "passed", "failed", "errored", "reason", "runs"}

    def test_a_split_asks_one_more_run_and_its_fail_gives_fail(self, env):
        env.fake(seq=[_batch(env, [FAIL, PASS]), _batch(env, [FAIL])])
        r = env.decide()
        assert (r["verdict"], r["passed"], r["failed"]) == ("fail", 1, 2)
        assert [x["passed"] for x in r["runs"]] == [False, True, False]

    def test_run_records_of_every_call_are_merged_in_order_with_their_graders(self, env):
        env.fake(seq=[_batch(env, [PASS, FAIL]), _batch(env, [PASS])])
        r = env.decide()
        runs = r["runs"]
        def record(run):
            return {"passed": run["score"] >= 1.0, "errored": False, "score": run["score"],
                    "graders": [{"name": g["name"], "passed": g["passed"]} for g in run["graders"]],
                    "duration_seconds": run["durationSeconds"], "cost_usd": run["costUsd"],
                    "judge_cost_usd": run["judgeCostUsd"]}

        expect = [record(PASS), record(FAIL), record(PASS)]
        assert runs == expect

    @pytest.mark.parametrize("n,pass_at,first", [(3, 2, "2"), (5, 3, "3"), (5, 4, "2"), (4, 1, "1")])
    def test_the_first_batch_is_the_smallest_that_could_decide(self, env, n, pass_at, first):
        env.cases[0].update(runs=n, pass_at=pass_at)
        env.fake(seq=[_batch(env, [PASS] * int(first))])
        env.decide()
        assert env.asked(env.case_calls[0], "--runs") == first

    def test_an_errored_run_in_the_first_batch_sizes_the_next_from_the_bar(self, env):
        env.cases[0].update(runs=5, pass_at=4)
        env.fake(seq=[_batch(env, [PASS, ERR]), _batch(env, [PASS, PASS]), _batch(env, [PASS])])
        r = env.decide()
        assert [env.asked(c, "--runs") for c in env.case_calls] == ["2", "2", "1"]
        assert (r["verdict"], r["passed"], r["errored"]) == ("pass", 4, 1)
        assert [x["errored"] for x in r["runs"]] == [False, True, False, False, False]

    def test_with_three_of_two_an_errored_run_leaves_one_more_run(self, env):
        env.fake(seq=[_batch(env, [PASS, ERR]), _batch(env, [FAIL])])
        r = env.decide()
        assert [env.asked(c, "--runs") for c in env.case_calls] == ["2", "1"]
        assert (r["verdict"], r["reason"]) == ("not-run", "runs-errored")

    def test_the_second_call_gets_the_cost_left_as_a_hard_cap(self, env):
        env.cases[0]["runner"] = dict(RUNNER, max_cost_usd=1.0)
        env.fake(seq=[_batch(env, [PASS, FAIL], costUsd=0.9), _batch(env, [PASS])])
        env.decide()
        first, second = env.case_calls
        assert env.asked(first, "--max-cost-usd") == "1.0"
        assert env.asked(second, "--max-cost-usd") == "0.1"

    @pytest.mark.parametrize("cost", [{}, {"costUsd": "0.5"}, {"costUsd": True}])
    def test_a_missing_or_invalid_cost_counts_as_the_whole_cap_and_starts_no_second_call(
            self, env, cost):
        doc = _result([PASS, FAIL])
        doc.pop("costUsd")
        doc.update(cost)
        env.fake(seq=[doc, _batch(env, [PASS])])
        r = env.decide()
        assert (r["verdict"], r["reason"]) == ("not-run", "cost-cap")
        assert len(env.case_calls) == 1
        assert [x["passed"] for x in r["runs"]] == [True, False]

    def test_a_first_call_that_spends_the_whole_cap_starts_no_second_call(self, env):
        env.cases[0]["runner"] = dict(RUNNER, max_cost_usd=1.0)
        env.fake(seq=[_batch(env, [PASS, FAIL], costUsd=1.0), _batch(env, [PASS])])
        r = env.decide()
        assert r["reason"] == "cost-cap"
        assert len(env.case_calls) == 1

    def test_a_batch_whose_runs_all_error_ends_the_case_without_another_call(self, env):
        env.fake(seq=[_batch(env, [ERR, ERR], costUsd=0), _batch(env, [PASS])])
        r = env.decide()
        assert (r["verdict"], r["reason"], r["errored"]) == ("not-run", "runs-errored", 2)
        assert len(env.case_calls) == 1

    def test_a_later_batch_whose_runs_all_error_ends_the_case_without_another_call(self, env):
        env.cases[0].update(runs=5, pass_at=4)
        env.fake(seq=[_batch(env, [PASS, ERR]), _batch(env, [ERR, ERR], costUsd=0),
                      _batch(env, [PASS])])
        r = env.decide()
        assert (r["verdict"], r["reason"]) == ("not-run", "runs-errored")
        assert len(env.case_calls) == 2
        assert [x["errored"] for x in r["runs"]] == [False, True, True, True]

    def test_the_canary_runs_once_however_many_batches_the_case_takes(self, env):
        env.fake(seq=[_batch(env, [PASS, FAIL]), _batch(env, [PASS])])
        env.decide()
        assert [c["canary"] for c in env.calls] == [True, False, False]

class _Clock:
    """A clock the test moves: each real runner call is made to take ``durations[i]`` seconds."""

    def __init__(self, durations):
        self.now, self.timeouts, self._durations = 1000.0, [], durations

    def execute(self, runner, cwd, timeout):
        self.timeouts.append(timeout)
        out = execute(runner, cwd, timeout)
        self.now += self._durations[len(self.timeouts) - 1]
        return out

    def __call__(self):
        return self.now


class TestBatchWallClockBudget:
    def _run(self, env, durations):
        env.fake(seq=[_batch(env, [PASS, FAIL]), _batch(env, [PASS])])
        clock = _Clock(durations)
        result = env.decide(skip_canary=True, clock=clock, execute=clock.execute)
        return result, clock

    def test_a_first_call_over_half_the_budget_leaves_no_second_call(self, env):
        result, _ = self._run(env, [300, 1])
        assert (result["verdict"], result["reason"]) == ("not-run", "timeout")
        assert len(env.case_calls) == 1
        assert [x["passed"] for x in result["runs"]] == [True, False]

    def test_a_second_call_that_fits_gets_what_is_left_of_the_budget(self, env):
        result, clock = self._run(env, [100, 1])
        assert result["verdict"] == "pass"
        assert len(env.case_calls) == 2
        assert clock.timeouts == [540, 440]

    def test_exactly_the_first_calls_elapsed_time_left_still_starts_the_second_call(self, env):
        result, _ = self._run(env, [270, 1])
        assert len(env.case_calls) == 2 and result["verdict"] == "pass"

    def test_one_second_less_than_the_first_calls_elapsed_time_does_not(self, env):
        result, _ = self._run(env, [271, 1])
        assert len(env.case_calls) == 1 and result["reason"] == "timeout"


def _canary_calls(env):
    return [c for c in env.calls if c["canary"]]


def _case_calls(env):
    return [c for c in env.calls if not c["canary"]]


class TestCanaryGatesTheCase:
    def test_a_passing_canary_lets_the_case_run_and_be_decided(self, env):
        env.fake(_result([PASS] * 3))
        r = env.decide()
        assert [c["canary"] for c in env.calls] == [True, False]
        assert (r["verdict"], r["reason"], r["passed"]) == ("pass", None, 2)

    def test_a_scored_fail_canary_is_runner_sandbox_unwritable_and_no_case_starts(self, env):
        env.fake(_result([PASS] * 3), canary=_result([FAIL]), canary_code=1)
        r = env.decide()
        assert _case_calls(env) == []
        assert (r["verdict"], r["reason"]) == ("not-run", "runner-sandbox-unwritable")

    def test_an_errored_canary_records_its_own_reason_and_no_case_starts(self, env):
        env.fake(_result([PASS] * 3), canary=_result([ERR]), canary_code=1)
        r = env.decide()
        assert _case_calls(env) == []
        assert (r["verdict"], r["reason"]) == ("not-run", "runs-errored")

    def test_a_canary_killed_by_the_bound_records_timeout_and_no_case_starts(self, env):
        env.fake(_result([PASS] * 3), canary=None, canary_sleep=60)
        start = time.monotonic()
        r = env.decide(timeout=2)
        assert time.monotonic() - start < 20
        assert _case_calls(env) == []
        assert (r["verdict"], r["reason"]) == ("not-run", "timeout")

    def test_a_canary_that_hits_the_cost_cap_records_cost_cap(self, env):
        env.fake(_result([PASS] * 3), canary=_fixture("partial_cost_ceiling"), canary_code=2)
        r = env.decide()
        assert _case_calls(env) == []
        assert r["reason"] == "cost-cap"

    def test_a_missing_runner_is_runner_missing_for_the_canary_too(self, env):
        r = env.decide()
        assert env.calls == []
        assert r["reason"] == "runner-missing"

    def test_the_canary_is_bounded_by_its_own_limit_below_the_total(self, env):
        env.mp.setattr(canary, "TIMEOUT_SECONDS", 1)
        env.fake(_result([PASS] * 3), canary=None, canary_sleep=60)
        start = time.monotonic()
        r = env.decide(timeout=30)
        assert time.monotonic() - start < 10
        assert _case_calls(env) == []
        assert r["reason"] == "timeout"

    def test_the_canary_and_the_case_share_the_total_bound(self, env):
        env.fake(None, canary_sleep=1.5, sleep=60)
        start = time.monotonic()
        r = env.decide(timeout=3)
        assert time.monotonic() - start < 4.5
        assert (r["verdict"], r["reason"]) == ("not-run", "timeout")


class TestCanaryRequest:
    def test_one_cheap_pinned_run_of_the_shipped_canary_case(self, env):
        env.fake(_result([PASS] * 3))
        env.decide()
        argv = _canary_calls(env)[0]["argv"]

        def after(flag):
            return argv[argv.index(flag) + 1]

        plugin = Path(argv[3])
        assert plugin == REPO_ROOT / "tools" / "portage" / "plugins" / "portage"
        assert after("--eval-dir") == "eval-canary"
        assert after("--case") == "sandbox-write"
        assert after("--runs") == "1"
        assert after("--model") == "claude-haiku-5-5"
        assert argv[argv.index("--allow-tools") + 1] == "Bash(touch *)"
        assert after("--json") == str(env.state / "canary-run.json")

    def test_the_shipped_canary_case_is_a_runnable_case_for_the_runner(self, env):
        env.fake(_result([PASS] * 3))
        env.decide()
        plugin = Path(_canary_calls(env)[0]["argv"][3])
        case = plugin / "eval-canary" / "sandbox-write"
        name = re.search(r"^name:\s*(\S+)\s*$", (case / "case.yaml").read_text(), re.M).group(1)
        assert name == "sandbox-write" == canary.CASE
        created = re.search(r"`touch (\S+)`", (case / "prompt.md").read_text()).group(1)
        graded = [
            re.search(r"^path:\s*(\S+)\s*$", g.read_text(), re.M).group(1)
            for g in (case / "graders").iterdir()
        ]
        assert graded == [created]


class TestRunnerOverride:
    def test_a_valid_override_is_the_program_for_both_canary_and_case(self, env):
        pinned = env.fake(_result([PASS] * 3), path=env.tmp / "pinned-claude")
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(pinned))
        assert not (env.bin / "claude").exists()
        r = env.decide()
        assert [c["canary"] for c in env.calls] == [True, False]
        assert env.calls[0]["argv"][0] == env.calls[1]["argv"][0] == str(pinned)
        assert r["verdict"] == "pass"

    def test_the_override_never_reaches_the_child_environment(self, env):
        pinned = env.fake(_result([PASS] * 3), path=env.tmp / "pinned-claude")
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(pinned))
        env.decide()
        assert len(env.calls) == 2
        for call in env.calls:
            assert "PORTAGE_EVAL_RUNNER" not in call["env"]

    @pytest.mark.parametrize("kind", ["relative", "missing", "not-executable", "directory"])
    def test_an_unusable_override_is_runner_missing_and_nothing_starts(self, env, kind, capsys):
        env.fake(_result([PASS] * 3))
        env.mp.chdir(env.tmp)
        plain = env.tmp / "plain"
        plain.write_text("x")
        plain.chmod(0o644)
        value = {"relative": "bin/claude", "missing": str(env.tmp / "nope"),
                 "not-executable": str(plain), "directory": str(env.tmp)}[kind]
        env.mp.setenv("PORTAGE_EVAL_RUNNER", value)
        r = env.decide()
        assert env.calls == []
        assert (r["verdict"], r["reason"]) == ("not-run", "runner-missing")
        assert "PORTAGE_EVAL_RUNNER" in capsys.readouterr().err

    def test_an_unset_override_uses_the_harnesss_own_lookup(self, env):
        env.fake(_result([PASS] * 3))
        env.mp.delenv("PORTAGE_EVAL_RUNNER", raising=False)
        env.decide()
        assert [c["argv"][0] for c in env.calls] == [str(env.bin / "claude")] * 2

    def test_a_pinned_binary_that_cannot_write_is_caught_by_the_canary(self, env):
        pinned = env.fake(_result([PASS] * 3), canary=_result([FAIL]), canary_code=1,
                          path=env.tmp / "pinned-claude")
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(pinned))
        r = env.decide()
        assert _case_calls(env) == []
        assert r["reason"] == "runner-sandbox-unwritable"


class TestOverrideTrust:
    def test_a_group_writable_override_is_runner_missing_naming_the_variable(self, env, capsys):
        pinned = env.fake(_result([PASS] * 3), path=env.tmp / "pinned-claude")
        pinned.chmod(0o775)
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(pinned))
        r = env.decide()
        assert env.calls == []
        assert r["reason"] == "runner-missing"
        assert "PORTAGE_EVAL_RUNNER" in capsys.readouterr().err

    def test_a_world_writable_override_is_refused(self, env):
        pinned = env.fake(_result([PASS] * 3), path=env.tmp / "pinned-claude")
        pinned.chmod(0o757)
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(pinned))
        r = env.decide()
        assert env.calls == []
        assert r["reason"] == "runner-missing"

    def test_a_symlink_is_judged_by_its_target(self, env):
        target = env.fake(_result([PASS] * 3), path=env.tmp / "real-claude")
        target.chmod(0o777)
        link = env.tmp / "link-claude"
        link.symlink_to(target)
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(link))
        r = env.decide()
        assert env.calls == []
        assert r["reason"] == "runner-missing"

    def test_a_symlink_to_a_private_target_is_accepted(self, env):
        target = env.fake(_result([PASS] * 3), path=env.tmp / "real-claude")
        link = env.tmp / "link-claude"
        link.symlink_to(target)
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(link))
        r = env.decide()
        assert r["verdict"] == "pass"

    def test_an_override_owned_by_someone_else_is_refused(self, env, monkeypatch):
        from portage.eval_core import run as core_run

        pinned = env.fake(_result([PASS] * 3), path=env.tmp / "pinned-claude")
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(pinned))
        monkeypatch.setattr(core_run, "_trusted_uids", lambda: {424242})
        r = env.decide()
        assert env.calls == []
        assert r["reason"] == "runner-missing"
