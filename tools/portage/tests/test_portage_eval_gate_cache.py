"""The eval gate's pass cache — a case's pass is reused while nothing it depends on changed.

Every test drives ``dispatch.main(["eval-gate", "run", ...])`` against the fake runner of the
run tests, on a real plugin tree under ``tmp_path``. The cache directory is pointed under
``tmp_path`` (``PORTAGE_CACHE_DIR``, the per-app override ``trailhead.paths`` honours). The
eval-command tests are the exception: the worker refuses a home under ``/tmp`` and ``tmp_path`` is
too long for the runner's temp-path limit, so their home is an empty throwaway directory under the
real ``~/.cache``, and the pass cache they use lives inside it.
"""

from __future__ import annotations

import json
import os
import pwd
import shutil
from pathlib import Path

import pytest

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)
from _portage_cli import contained_tempdir  # noqa: F401  (autouse fixture)

from portage.eval_command import local, request
from portage.eval_gate import cache
from test_portage_eval_command import _short_home
from test_portage_eval_gate_run import ERR, FAIL, PASS, RUNNER, Env, _result


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path, monkeypatch)
    e.cache = tmp_path / "cache"
    monkeypatch.setenv("PORTAGE_CACHE_DIR", str(e.cache))
    plugin = e.repo / "plugins" / "p"
    files = {
        "evals/c1/case.yaml": "name: c1\nscaffold: scaffold.sh\n",
        "evals/c1/fixtures/seed.txt": "seed\n",
        "evals/c2/case.yaml": "name: c2\nscaffold: fixture-env.sh\n",
        "evals/scaffold.sh": "echo scaffold\n",
        "evals/fixture-env.sh": "echo env\n",
        "evals/README.md": "corpus notes\n",
        "evals/eval-gate.json": "{}\n",
        "evals/notes/readme.md": "not a scaffold\n",
        "skills/s/SKILL.md": "measured prose\n",
        "skills/other/OTHER.md": "unrelated prose\n",
    }
    for rel, text in files.items():
        (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
        (plugin / rel).write_text(text)
    e.plugin = plugin
    e.cases[0]["measures"] = ["skills/s"]
    e.plan()
    e.fake(pool=_result([PASS] * 12, costUsd=0.1), code=0)
    yield e
    shutil.rmtree(e.root, ignore_errors=True)


def _cache_files(env) -> list[Path]:
    d = env.cache / "eval-gate"
    return sorted(d.glob("*.json")) if d.is_dir() else []


def _run_twice(env, between=None):
    assert env.run() == 0
    first = env.result()
    before = len(env.case_calls)
    if between:
        between()
        env.plan()
    assert env.run() == 0
    return first, env.result(), len(env.case_calls) - before


class TestReuse:
    def test_a_first_pass_runs_the_runner_and_stores_a_file(self, env):
        assert env.run() == 0
        assert len(env.case_calls) == 1
        r = env.result()
        assert (r["verdict"], r["cached"]) == ("pass", False)
        files = _cache_files(env)
        assert len(files) == 1
        stored = json.loads(files[0].read_text())
        assert stored["verdict"] == "pass" and stored["passed"] == 2

    def test_an_unchanged_second_run_calls_no_runner_and_no_canary_and_is_cached(self, env):
        assert env.run() == 0
        calls = len(env.calls)
        assert env.run() == 0
        assert len(env.calls) == calls
        r = env.result()
        assert (r["verdict"], r["cached"], r["reason"]) == ("pass", True, None)
        assert (r["passed"], r["failed"], r["errored"]) == (2, 0, 0)
        assert len(r["runs"]) == 2 and r["runs"][0]["graders"]

    def test_a_stored_pass_keeps_each_runs_duration_cost_and_judge_cost(self, env):
        timed = [dict(PASS, durationSeconds=10.5, costUsd=0.2, judgeCostUsd=0.01),
                 dict(PASS, durationSeconds=20, costUsd=0.3, judgeCostUsd=0.02)]
        env.fake(pool=_result(timed, costUsd=0.1))
        assert env.run() == 0
        assert env.run() == 0
        r = env.result()
        assert r["cached"] is True
        assert [(x["duration_seconds"], x["cost_usd"], x["judge_cost_usd"]) for x in r["runs"]] == [
            (10.5, 0.2, 0.01), (20, 0.3, 0.02)]

    def test_a_pass_stored_without_the_timing_fields_is_still_a_hit_and_reads_them_as_null(self, env):
        assert env.run() == 0
        stored = _cache_files(env)[0]
        doc = json.loads(stored.read_text())
        for run in doc["runs"]:
            for k in ("duration_seconds", "cost_usd", "judge_cost_usd"):
                del run[k]
        stored.write_text(json.dumps(doc))
        before = len(env.case_calls)
        assert env.run() == 0
        r = env.result()
        assert (r["cached"], len(env.case_calls)) == (True, before)
        assert [(x["duration_seconds"], x["cost_usd"], x["judge_cost_usd"]) for x in r["runs"]] == [
            (None, None, None)] * 2

    def test_a_hit_needs_no_canary_state(self, env):
        assert env.run() == 0
        (env.state / "canary.json").unlink()
        calls = len(env.calls)
        assert env.run() == 0
        assert len(env.calls) == calls and not (env.state / "canary.json").exists()

    def test_a_plan_entry_without_measures_still_caches(self, env):
        del env.cases[0]["measures"]
        env.plan()
        first, second, runner_calls = _run_twice(env)
        assert (first["cached"], second["cached"], runner_calls) == (False, True, 0)

    def test_the_cache_lives_under_the_injected_xdg_cache_home(self, env):
        env.mp.delenv("PORTAGE_CACHE_DIR")
        xdg = env.root / "x"
        env.mp.setenv("XDG_CACHE_HOME", str(xdg))
        assert env.run() == 0
        assert len(list((xdg / "portage" / "eval-gate").glob("*.json"))) == 1


def _edit(path_of):
    def go(env):
        p = path_of(env)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(p.read_text() + "changed\n" if p.exists() else "new\n")
    return go


def _chmod_x(path_of):
    def go(env):
        os.chmod(path_of(env), 0o755)
    return go


def _runner_model(env):
    env.cases[0]["runner"] = {**RUNNER, "model": "opus"}
    env.plan()


def _pass_at(env):
    env.cases[0]["pass_at"] = 3
    env.plan()


def _runs(env):
    env.cases[0]["runs"] = 2
    env.plan()


class TestMisses:
    @pytest.mark.parametrize("change", [
        pytest.param(_edit(lambda e: e.plugin / "skills/s/SKILL.md"), id="measured-prose-file"),
        pytest.param(_edit(lambda e: e.plugin / "evals/c1/case.yaml"), id="case-directory-file"),
        pytest.param(_edit(lambda e: e.plugin / "evals/c1/fixtures/seed.txt"), id="case-subdirectory-file"),
        pytest.param(_edit(lambda e: e.plugin / "evals/scaffold.sh"), id="corpus-scaffold"),
        pytest.param(_edit(lambda e: e.plugin / "evals/c1/added.md"), id="file-added-to-the-case"),
        pytest.param(_chmod_x(lambda e: e.plugin / "skills/s/SKILL.md"), id="measured-file-exec-bit"),
        pytest.param(_chmod_x(lambda e: e.plugin / "evals/c1/fixtures/seed.txt"), id="case-file-exec-bit"),
        pytest.param(_chmod_x(lambda e: e.plugin / "evals/scaffold.sh"), id="scaffold-exec-bit"),
        pytest.param(_runner_model, id="runner-model"),
        pytest.param(_pass_at, id="pass-at"),
        pytest.param(_runs, id="runs"),
    ])
    def test_a_change_to_an_input_calls_the_runner_again(self, env, change):
        _, second, runner_calls = _run_twice(env, lambda: change(env))
        assert runner_calls >= 1
        assert second["cached"] is False

    @pytest.mark.parametrize("change", [
        pytest.param(_edit(lambda e: e.plugin / "skills/other/OTHER.md"), id="unrelated-plugin-file"),
        pytest.param(_edit(lambda e: e.plugin / "evals/c2/case.yaml"), id="another-cases-file"),
        pytest.param(_edit(lambda e: e.plugin / "evals/eval-gate.json"), id="the-mapping-file"),
        pytest.param(_edit(lambda e: e.plugin / "evals/fixture-env.sh"), id="a-shared-file-only-another-case-names"),
        pytest.param(_edit(lambda e: e.plugin / "evals/README.md"), id="the-corpus-readme"),
        pytest.param(_edit(lambda e: e.plugin / "evals/notes/readme.md"), id="a-subdirectory-of-evals"),
    ])
    def test_a_change_outside_the_inputs_is_still_a_hit(self, env, change):
        _, second, runner_calls = _run_twice(env, lambda: change(env))
        assert (runner_calls, second["cached"]) == (0, True)

    def test_a_measured_directory_is_part_of_the_key(self, env):
        env.cases[0]["measures"] = ["skills"]
        env.plan()
        _, second, runner_calls = _run_twice(
            env, lambda: _edit(lambda e: e.plugin / "skills/other/OTHER.md")(env))
        assert (runner_calls >= 1, second["cached"]) == (True, False)


class TestOnlyPassesAreStored:
    @pytest.mark.parametrize("runs,verdict", [([FAIL] * 12, "fail"), ([ERR] * 12, "not-run")])
    def test_a_fail_or_not_run_writes_nothing_and_the_next_run_calls_the_runner(self, env, runs, verdict):
        env.fake(pool=_result(runs, costUsd=0.1), code=1)
        _, second, runner_calls = _run_twice(env)
        assert _cache_files(env) == []
        assert runner_calls >= 1
        assert (second["verdict"], second["cached"]) == (verdict, False)


class TestRefusedOrBrokenCache:
    def _prime(self, env):
        assert env.run() == 0
        assert len(_cache_files(env)) == 1

    def test_a_group_writable_cache_directory_is_a_miss(self, env):
        self._prime(env)
        os.chmod(env.cache / "eval-gate", 0o770)
        before = len(env.case_calls)
        assert env.run() == 0
        assert len(env.case_calls) == before + 1
        assert env.result()["cached"] is False

    def test_a_symlinked_cache_directory_is_a_miss(self, env):
        self._prime(env)
        real = env.cache / "real-eval-gate"
        (env.cache / "eval-gate").rename(real)
        (env.cache / "eval-gate").symlink_to(real)
        before = len(env.case_calls)
        assert env.run() == 0
        assert len(env.case_calls) == before + 1
        assert env.result()["cached"] is False

    def test_a_refused_cache_directory_is_never_written(self, env):
        (env.cache / "eval-gate").mkdir(parents=True, mode=0o770)
        os.chmod(env.cache / "eval-gate", 0o770)
        assert env.run() == 0
        assert env.result()["verdict"] == "pass"
        assert _cache_files(env) == []

    @pytest.mark.parametrize("text", ["{not json", "[]", '{"verdict": "fail"}',
                                      '{"verdict": "fail", "passed": 0, "failed": 3, "errored": 0, "runs": []}',
                                      '{"verdict": "pass", "passed": "two", "failed": 0, "errored": 0, "runs": []}',
                                      '{"verdict": "pass", "passed": 2, "failed": 0, "errored": 0, "runs": "x"}'])
    def test_a_corrupt_cache_file_is_a_miss(self, env, text):
        self._prime(env)
        _cache_files(env)[0].write_text(text)
        before = len(env.case_calls)
        assert env.run() == 0
        assert len(env.case_calls) == before + 1
        assert env.result()["cached"] is False

    def test_a_miss_after_a_corrupt_file_repairs_it(self, env):
        self._prime(env)
        _cache_files(env)[0].write_text("{not json")
        assert env.run() == 0
        before = len(env.calls)
        assert env.run() == 0
        assert len(env.calls) == before and env.result()["cached"] is True


class TestFingerprint:
    def _fp(self, env):
        return cache.fingerprint(env.plugin, env.cases[0])

    def test_the_same_tree_gives_the_same_key_and_an_edit_gives_another(self, env):
        a = self._fp(env)
        assert a == self._fp(env)
        (env.plugin / "skills/s/SKILL.md").write_text("different\n")
        assert self._fp(env) != a

    def test_a_symlink_among_the_inputs_makes_the_case_uncacheable(self, env):
        outside = env.tmp / "outside.txt"
        outside.write_text("one\n")
        (env.plugin / "evals/c1/link").symlink_to(outside)
        assert self._fp(env) is None

    def test_an_exec_bit_change_changes_the_key(self, env):
        a = self._fp(env)
        os.chmod(env.plugin / "skills/s/SKILL.md", 0o755)
        assert self._fp(env) != a


class TestSharedFilesInTheKey:
    def _fp(self, env):
        return cache.fingerprint(env.plugin, env.cases[0])

    def _write(self, env, rel, text):
        p = env.plugin / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def _changes(self, env, rel):
        before = self._fp(env)
        p = env.plugin / rel
        p.write_text(p.read_text() + "# changed\n")
        return self._fp(env) != before

    def test_a_shared_file_a_scaffold_it_reaches_names_is_in_the_key(self, env):
        self._write(env, "evals/scaffold.sh", "source helper-a.sh\n")
        self._write(env, "evals/helper-a.sh", "source helper-b.sh\n")
        self._write(env, "evals/helper-b.sh", "echo leaf\n")
        self._write(env, "evals/helper-c.sh", "echo c\n")
        self._write(env, "evals/c2/other.md", "uses helper-c.sh\n")
        assert self._changes(env, "evals/helper-a.sh")
        assert self._changes(env, "evals/helper-b.sh")
        assert not self._changes(env, "evals/helper-c.sh")

    def test_a_cycle_between_shared_files_terminates_and_both_are_in_the_key(self, env):
        self._write(env, "evals/scaffold.sh", "source helper-a.sh\n")
        self._write(env, "evals/helper-a.sh", "source helper-b.sh\n")
        self._write(env, "evals/helper-b.sh", "source helper-a.sh\n")
        assert self._changes(env, "evals/helper-a.sh")
        assert self._changes(env, "evals/helper-b.sh")

    def test_a_name_in_a_case_files_prose_is_in_the_key(self, env):
        self._write(env, "evals/helper-p.sh", "echo p\n")
        assert not self._changes(env, "evals/helper-p.sh")
        self._write(env, "evals/c1/expected.md", "The scaffold sources helper-p.sh.\n")
        assert self._changes(env, "evals/helper-p.sh")

    def test_a_name_in_a_nested_case_file_is_in_the_key(self, env):
        self._write(env, "evals/c1/fixtures/deep/run.sh", "bash ../../../helper-n.sh\n")
        self._write(env, "evals/helper-n.sh", "echo n\n")
        assert self._changes(env, "evals/helper-n.sh")

    def test_the_mapping_file_stays_out_of_the_key_even_when_a_case_names_it(self, env):
        self._write(env, "evals/helper-m.sh", "echo m\n")
        self._write(env, "evals/c1/expected.md", "Reads eval-gate.json and helper-m.sh.\n")
        assert self._changes(env, "evals/helper-m.sh")
        assert not self._changes(env, "evals/eval-gate.json")

    def test_a_symlink_directly_under_evals_makes_every_case_uncacheable(self, env):
        outside = env.tmp / "outside.txt"
        outside.write_text("x\n")
        (env.plugin / "evals/link.sh").symlink_to(outside)
        assert self._fp(env) is None
        assert cache.fingerprint(env.plugin, env.cases[0] | {"case": "c2"}) is None

    def test_a_real_corpus_case_keys_on_the_scaffold_it_names_only(self, tmp_path):
        src = Path(__file__).resolve().parents[1] / "plugins" / "portage"
        plugin = tmp_path / "portage"
        shutil.copytree(src / "evals", plugin / "evals", symlinks=True)
        entry = {"plugin_root": "plugins/portage", "case": "monitor-runs-the-merge-tier-before-merging",
                 "runs": 3, "pass_at": 2, "runner": RUNNER}

        def moves(rel):
            before = cache.fingerprint(plugin, entry)
            p = plugin / rel
            p.write_text(p.read_text() + "changed\n")
            return cache.fingerprint(plugin, entry) != before

        assert moves("evals/monitor-merge-tier-fixture-env.sh")
        assert not moves("evals/approval-fixture-env.sh")
        assert not moves("evals/README.md")


class TestNeverCachedOrServed:
    @pytest.mark.parametrize("where", [
        pytest.param("evals/c1/link.txt", id="case-directory"),
        pytest.param("skills/s/link.md", id="measured-directory"),
        pytest.param("evals/link.sh", id="corpus-scaffold"),
    ])
    def test_a_symlink_among_the_inputs_is_never_stored_and_never_hit(self, env, where):
        target = env.tmp / "outside.txt"
        target.write_text("one\n")
        (env.plugin / where).symlink_to(target)
        env.plan()
        first, second, runner_calls = _run_twice(env)
        assert (first["verdict"], first["cached"]) == ("pass", False)
        assert (second["cached"], runner_calls) == (False, 1)
        assert _cache_files(env) == []

    def test_a_measure_path_that_is_itself_a_symlink_is_never_stored(self, env):
        (env.plugin / "skills/rootlink").symlink_to("s")
        env.cases[0]["measures"] = ["skills/rootlink"]
        env.plan()
        first, second, runner_calls = _run_twice(env)
        assert (first["verdict"], second["cached"], runner_calls) == ("pass", False, 1)
        assert _cache_files(env) == []

    def test_a_symlink_never_hits_even_over_an_entry_stored_before_it_appeared(self, env):
        assert env.run() == 0
        assert len(_cache_files(env)) == 1
        target = env.tmp / "outside.txt"
        target.write_text("one\n")
        (env.plugin / "evals/c1/link.txt").symlink_to(target)
        env.plan()
        before = len(env.case_calls)
        assert env.run() == 0
        assert len(env.case_calls) == before + 1 and env.result()["cached"] is False

    def test_a_runner_override_neither_reads_nor_writes_the_cache(self, env):
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(env.bin / "claude"))
        first, second, runner_calls = _run_twice(env)
        assert (first["verdict"], second["cached"], runner_calls) == ("pass", False, 1)
        assert _cache_files(env) == []

    def test_a_runner_override_does_not_serve_an_entry_stored_without_it(self, env):
        assert env.run() == 0
        assert len(_cache_files(env)) == 1
        env.mp.setenv("PORTAGE_EVAL_RUNNER", str(env.bin / "claude"))
        before = len(env.case_calls)
        assert env.run() == 0
        assert len(env.case_calls) == before + 1 and env.result()["cached"] is False

    def test_a_pass_whose_inputs_changed_during_the_run_is_not_stored(self, env):
        exe = env.bin / "claude"
        touched = env.plugin / "skills/s/SKILL.md"
        exe.write_text(exe.read_text().replace(
            "\n", f"\nopen({str(touched)!r}, 'a').write('mid-run\\n')\n", 1))
        assert env.run() == 0
        assert env.result()["verdict"] == "pass"
        assert _cache_files(env) == []


class TestCrossModelReuse:
    def _entries(self, tmp_path, capsys, runner_extra=None, name="xrepo"):
        import json as _json
        import subprocess
        from portage.cli import dispatch
        repo = tmp_path / name
        (repo / "p" / "evals" / "c").mkdir(parents=True)
        (repo / "p" / "skills").mkdir()
        (repo / "p" / "skills" / "a.md").write_text("x\n")
        (repo / "p" / "evals" / "c" / "case.yaml").write_text("name: c\n")
        (repo / "p" / "evals" / "eval-gate.json").write_text(_json.dumps({
            "schema_version": 1,
            "runner": {"model": "opus", "push_model": "sonnet", "allow_tools": ["Read"], "max_cost_usd": 2.0,
                       **(runner_extra or {})},
            "cases": {"c": {"measures": ["skills/a.md"]}}}))

        def git(*a):
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                            "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
        git("init", "-b", "main")
        git("add", "-A")
        git("commit", "-m", "c")
        git("branch", "base")
        git("checkout", "-b", "feature")
        (repo / "p" / "skills" / "a.md").write_text("changed\n")
        git("commit", "-am", "c2")
        entries = {}
        for tier in ("push", "merge"):
            capsys.readouterr()
            dispatch.main(["eval-gate", "plan", "--repo", str(repo), "--opt-in", "--base", "base", "--tier", tier])
            out = capsys.readouterr().out
            state = next(ln for ln in out.splitlines() if ln.startswith("state: "))[len("state: "):]
            entries[tier] = _json.loads((Path(state) / "plan.json").read_text())["cases"][0]
        return repo / "p", entries

    def test_build_session_runs_leaves_both_tiers_pass_cache_keys_unchanged(self, tmp_path, capsys):
        plain, plain_entries = self._entries(tmp_path, capsys)
        counted, counted_entries = self._entries(tmp_path, capsys, {"build_session_runs": 4}, "yrepo")
        for tier in ("push", "merge"):
            assert cache.fingerprint(counted, counted_entries[tier]) == cache.fingerprint(plain, plain_entries[tier])

    @pytest.mark.parametrize("stored,looked_up", [("push", "merge"), ("merge", "push")])
    def test_a_pass_stored_for_one_tier_is_not_found_for_the_other(self, tmp_path, monkeypatch, capsys,
                                                                    stored, looked_up):
        cdir = {"PORTAGE_CACHE_DIR": str(tmp_path / "cache")}
        plugin, entries = self._entries(tmp_path, capsys)
        assert entries["push"]["runner"]["model"] != entries["merge"]["runner"]["model"]
        result = {"verdict": "pass", "passed": 2, "failed": 0, "errored": 0, "runs": []}
        fp = {t: cache.fingerprint(plugin, e) for t, e in entries.items()}
        cache.store(fp[stored], result, cdir)
        assert cache.lookup(fp[stored], cdir) is not None
        assert cache.lookup(fp[looked_up], cdir) is None


TIER_MODELS = {"push": "sonnet", "merge": "opus"}
CACHE_HOMES = ["xdg-cache-home", "portage-cache-dir", "home-fallback"]


@pytest.fixture
def cheap(env, monkeypatch):
    """The gate and an eval-command worker sharing one short throwaway HOME, the gate's runner unpinned.

    The worker refuses a HOME under /tmp and a long one, so the home comes from the eval-command
    tests' own helper, based on the account's home because the env fixture has already moved HOME.
    Only that empty throwaway directory sits under the real ~/.cache; the pass cache lives inside it
    and is removed with it. The gate case has no measures, so a request case (which carries none)
    hashes the same files the gate does, and a request at the gate entry's own runs and bar computes
    the gate's key."""
    home = _short_home(Path(pwd.getpwuid(os.getuid()).pw_dir) / ".cache")
    for var in ("XDG_STATE_HOME", "XDG_CACHE_HOME", "PORTAGE_CACHE_DIR", "PORTAGE_EVAL_RUNNER"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(home))
    del env.cases[0]["measures"]
    env.home = home
    yield env
    shutil.rmtree(home, ignore_errors=True)


def _use_tier(env, tier):
    env.cases[0]["runner"] = {**RUNNER, "model": TIER_MODELS[tier]}
    env.plan()


def _cache_lives_at(env, monkeypatch, where):
    if where == "xdg-cache-home":
        monkeypatch.setenv("XDG_CACHE_HOME", str(env.home / "x"))
    elif where == "portage-cache-dir":
        monkeypatch.setenv("PORTAGE_CACHE_DIR", str(env.home / "c"))


def _seed_gate_pass(env):
    """Store a pass under the key the gate computes for its case, in the cache the environment names."""
    cache.store(cache.fingerprint(env.plugin, env.cases[0]),
                {"verdict": "pass", "passed": 2, "failed": 0, "errored": 0, "runs": []}, dict(os.environ))


def _request_passes(env, bar):
    """Run an eval-command request for the gate's case on the tier's model, at the bar named.

    cheap is the build-session request (one run, the mapping's bar riding along). full-bar and
    unmapped run the gate entry's own runs and pass bar, so the request's would-be pass-cache key
    equals the gate's: unmapped is the shape the --full-bar request and a mapping with no
    build_session_runs both send, with no mapping values; full-bar keeps the mapping values beside
    the full runs and bar."""
    entry = env.cases[0]
    case = {"case": entry["case"], "runs": 1, "pass_at": 1, "runner": entry["runner"],
            "mapping_runs": entry["runs"], "mapping_pass_at": entry["pass_at"]}
    if bar != "cheap":
        case.update(runs=entry["runs"], pass_at=entry["pass_at"])
    if bar == "unmapped":
        del case["mapping_runs"], case["mapping_pass_at"]
    _, path = request.create_request({"repo": str(env.repo), "plugin_root": entry["plugin_root"],
                                      "cases": [case], "started_in_sandbox": False})
    local.run_worker(path)
    result = json.loads((path / "result.json").read_text())["cases"][0]
    assert result["verdict"] == "pass"


@pytest.mark.parametrize("tier", TIER_MODELS)
@pytest.mark.parametrize("where", CACHE_HOMES)
class TestACheapPassNeverAnswersAGateLookup:
    def test_a_pass_seeded_under_the_gates_key_is_answered_from_the_cache(self, cheap, monkeypatch, where, tier):
        _cache_lives_at(cheap, monkeypatch, where)
        _use_tier(cheap, tier)
        _seed_gate_pass(cheap)
        assert cheap.run() == 0
        assert (cheap.result()["cached"], len(cheap.case_calls)) == (True, 0)

    @pytest.mark.parametrize("bar", ["cheap", "full-bar", "unmapped"])
    def test_a_case_passed_through_the_eval_command_still_starts_the_gates_runner(
            self, cheap, monkeypatch, where, tier, bar):
        _cache_lives_at(cheap, monkeypatch, where)
        _use_tier(cheap, tier)
        _request_passes(cheap, bar)
        before = len(cheap.case_calls)
        assert cheap.run() == 0
        assert (cheap.result()["cached"], len(cheap.case_calls) - before) == (False, 1)
