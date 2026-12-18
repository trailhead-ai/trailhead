"""What `portage eval-gate` adds to the sandbox-write canary: one canary per state dir, and the
shipped canary never counted as a gated case.

Every test drives the real ``dispatch.main(["eval-gate", ...])`` against the fake runner of
``_eval_runner_fake``; the real ``claude`` is never started.
"""

from __future__ import annotations

import json
import shutil

import pytest

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)
from _portage_cli import contained_tempdir  # noqa: F401  (autouse fixture)

from _eval_runner_fake import FAIL, PASS, Env, _result
from portage.eval_core import canary
from portage.eval_core.mapping import unmapped_runner_cases
from test_portage_eval_gate_plan import _commit, _corpus, _git, _plan, _write


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    e.plan()
    yield e
    shutil.rmtree(e.root, ignore_errors=True)


def _canary_calls(env):
    return [c for c in env.calls if c["canary"]]


def _case_calls(env):
    return [c for c in env.calls if not c["canary"]]


class TestCanaryIsCached:
    def test_two_runs_in_one_state_dir_invoke_the_canary_once(self, env):
        env.cases.append(dict(env.cases[0], case="c2"))
        env.plan()
        env.fake(_result([PASS] * 3))
        assert env.run("c1") == 0
        assert env.run("c2") == 0
        assert len(_canary_calls(env)) == 1
        assert len(_case_calls(env)) == 2

    def test_the_cached_result_is_what_the_second_case_is_gated_on(self, env):
        env.cases.append(dict(env.cases[0], case="c2"))
        env.plan()
        env.fake(_result([PASS] * 3), canary=_result([FAIL]), canary_code=1)
        assert env.run("c1") == 0
        assert env.run("c2") == 0
        assert len(_canary_calls(env)) == 1
        assert env.result("c2")["reason"] == "runner-sandbox-unwritable"

    def test_canary_json_records_the_decision(self, env):
        env.fake(_result([PASS] * 3), canary=_result([FAIL]), canary_code=1)
        assert env.run() == 0
        doc = json.loads((env.state / "canary.json").read_text())
        assert (doc["case"], doc["verdict"], doc["reason"]) == ("sandbox-write", "fail", None)
        assert set(doc) == {"case", "verdict", "passed", "failed", "errored", "reason", "runs"}

    def test_an_unreadable_cache_runs_the_canary_again(self, env):
        (env.state / "canary.json").write_text("{not json")
        env.fake(_result([PASS] * 3))
        assert env.run() == 0
        assert len(_canary_calls(env)) == 1
        assert json.loads((env.state / "canary.json").read_text())["verdict"] == "pass"




class TestCanaryIsNeverAGatedCase:
    def _repo_with_canary(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        _corpus(repo, "plugins/portage", {"alpha": {"measures": ["skills/a.md"]}})
        _commit(repo, "base")
        _git(repo, "branch", "base")
        _git(repo, "checkout", "-b", "feature")
        shipped = canary.plugin_dir() / canary.EVAL_DIR
        files = [f for f in shipped.rglob("*") if f.is_file()]
        assert files
        for f in files:
            _write(repo, f"plugins/portage/{canary.EVAL_DIR}/{f.relative_to(shipped)}", f.read_text())
        _commit(repo, "canary")
        return repo

    def test_a_branch_touching_only_the_shipped_canary_maps_no_cases(self, tmp_path, capsys):
        repo = self._repo_with_canary(tmp_path)
        rc, plan, _ = _plan(repo, capsys, "--base", "base")
        assert (rc, plan["status"], plan["cases"]) == (0, "no-cases-mapped", [])

    def test_the_corpus_beside_the_canary_reports_no_unmapped_case(self, tmp_path):
        repo = self._repo_with_canary(tmp_path)
        assert unmapped_runner_cases(repo / "plugins" / "portage" / "evals") == []


