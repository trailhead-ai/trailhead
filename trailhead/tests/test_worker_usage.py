"""The harness seam's worker dispatch and token-usage reads, and the `trailhead worker` verbs.

Transcripts are fixtures under tmp_path laid out the way Claude Code writes them:
`<claude-dir>/projects/<key>/<session>.jsonl` and `.../<session>/subagents/agent-<id>.jsonl`.
"""

import json
import sys
from pathlib import Path
from io import StringIO

import pytest

from trailhead.harness import ClaudeCodeHarness
from trailhead.harness.base import UsageUnreadable, WorkerDispatch

SESSION = "11111111-2222-3333-4444-555555555555"
KEY = "-ws"


def _asst(mid, model="claude-sonnet-5-5", inp=0, out=0, cache_read=0, cache_write=0):
    usage = {
        "input_tokens": inp,
        "cache_creation_input_tokens": cache_write,
        "cache_read_input_tokens": cache_read,
        "output_tokens": out,
    }
    return {"type": "assistant", "message": {"id": mid, "model": model, "usage": usage, "content": []}}


def _write(path, rows, *, cut=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r) + "\n" for r in rows)
    path.write_text(text[: -len('"}}\n')] if cut else text)
    return path


class _Store:
    def __init__(self, tmp_path):
        self.env = {"TRAILHEAD_CLAUDE_DIR": str(tmp_path / "claude")}
        self.proj = tmp_path / "claude" / "projects" / KEY
        self.sub = self.proj / SESSION / "subagents"

    def operator(self, rows, **kw):
        return _write(self.proj / f"{SESSION}.jsonl", rows, **kw)

    def worker(self, worker_id, rows, **kw):
        return _write(self.sub / f"agent-{worker_id}.jsonl", rows, **kw)


@pytest.fixture
def store(tmp_path):
    return _Store(tmp_path)


def _tokens(inp=0, out=0, cache_read=0, cache_write=0):
    return {
        "input_tokens": inp,
        "cache_creation_input_tokens": cache_write,
        "cache_read_input_tokens": cache_read,
        "output_tokens": out,
    }


def _worker_usage(store, worker_id):
    return ClaudeCodeHarness().worker_usage(SESSION, worker_id, env=store.env)


def _session_usage(store):
    return ClaudeCodeHarness().session_usage(SESSION, env=store.env)


def test_worker_usage_counts_streamed_duplicates_of_one_message_id_once(store):
    store.worker(
        "aaa", [_asst("m1", inp=5, out=7), _asst("m1", inp=5, out=7), _asst("m1", inp=5, out=7), _asst("m2", out=1)]
    )
    assert _worker_usage(store, "aaa") == {"claude-sonnet-5-5": _tokens(inp=5, out=8)}


def test_worker_usage_ignores_a_line_with_all_zero_usage(store):
    store.worker("aaa", [_asst("m1"), _asst("m2", model="claude-opus-5-5"), _asst("m3", out=3)])
    assert _worker_usage(store, "aaa") == {"claude-sonnet-5-5": _tokens(out=3)}


def test_worker_usage_totals_two_models_separately(store):
    store.worker(
        "aaa",
        [
            _asst("m1", out=2, cache_read=10),
            _asst("m2", model="claude-opus-5-5", out=4, cache_write=6),
            _asst("m3", out=1),
        ],
    )
    assert _worker_usage(store, "aaa") == {
        "claude-sonnet-5-5": _tokens(out=3, cache_read=10),
        "claude-opus-5-5": _tokens(out=4, cache_write=6),
    }


@pytest.mark.parametrize("named,expected_out", [("aaa", 3), ("bbb", 40)])
def test_worker_usage_sums_only_the_named_workers_file(store, named, expected_out):
    store.worker("aaa", [_asst("m1", out=3)])
    store.worker("bbb", [_asst("m2", out=40)])
    assert _worker_usage(store, named) == {"claude-sonnet-5-5": _tokens(out=expected_out)}


def test_session_usage_counts_the_sessions_own_lines_and_none_of_its_workers(store):
    store.operator(
        [
            _asst("o1", out=5),
            _asst("o1", out=5),
            _asst("o2", model="<synthetic>", out=99),
            _asst("o3", model="claude-opus-5-5", inp=2),
        ]
    )
    store.worker("aaa", [_asst("w1", out=1000)])
    assert _session_usage(store) == {"claude-sonnet-5-5": _tokens(out=5), "claude-opus-5-5": _tokens(inp=2)}


def test_a_missing_worker_transcript_is_unreadable_not_zero(store):
    store.worker("bbb", [_asst("m1", out=1)])
    assert _worker_usage(store, "aaa") == UsageUnreadable("worker-transcript-missing")


def test_a_missing_session_transcript_is_unreadable_not_zero(store):
    assert _session_usage(store) == UsageUnreadable("session-transcript-missing")


def test_a_worker_transcript_cut_off_mid_line_is_unreadable_not_a_short_total(store):
    store.worker("aaa", [_asst("m1", out=1), _asst("m2", out=2)], cut=True)
    assert _worker_usage(store, "aaa") == UsageUnreadable("malformed-line")


def test_a_session_transcript_cut_off_mid_line_is_unreadable_not_a_short_total(store):
    store.operator([_asst("o1", out=1), _asst("o2", out=2)], cut=True)
    assert _session_usage(store) == UsageUnreadable("malformed-line")


def test_a_worker_transcript_that_is_a_symlink_is_unreadable(store, tmp_path):
    real = _write(tmp_path / "elsewhere.jsonl", [_asst("m1", out=1)])
    store.sub.mkdir(parents=True)
    (store.sub / "agent-aaa.jsonl").symlink_to(real)
    assert _worker_usage(store, "aaa") == UsageUnreadable("worker-transcript-unreadable")


@pytest.mark.parametrize("bad", ["../planted", "a/b", "a..b", ""])
def test_a_session_id_with_a_separator_or_dot_dot_is_refused_before_any_file_is_opened(store, bad):
    _write(store.proj.parent / "planted.jsonl", [_asst("m1", out=9)])
    h = ClaudeCodeHarness()
    assert h.session_usage(bad, env=store.env) == UsageUnreadable("invalid-session-id")
    assert h.worker_usage(bad, "aaa", env=store.env) == UsageUnreadable("invalid-session-id")


@pytest.mark.parametrize("bad", ["x/../../../planted", "a/b", "a..b", ""])
def test_a_worker_id_with_a_separator_or_dot_dot_is_refused_before_any_file_is_opened(store, bad):
    (store.sub / "agent-x").mkdir(parents=True)
    _write(store.proj / "planted.jsonl", [_asst("m1", out=9)])
    assert _worker_usage(store, bad) == UsageUnreadable("invalid-worker-id")


def _fork_rows(parent_id, own):
    ref = {"type": "fork-context-ref", "agentId": "fff", "parentSessionId": parent_id, "contextLength": 3}
    return [ref, _asst("spawn", model="claude-opus-5-5", inp=2, out=548), *own]


def test_worker_usage_for_a_fork_leaves_out_the_replayed_spawning_message(store):
    store.operator([_asst("o1", out=1), _asst("spawn", model="claude-opus-5-5", inp=2, out=548)])
    store.worker(
        "fff",
        _fork_rows(
            SESSION, [_asst("f1", model="claude-opus-5-5", out=30), _asst("f1", model="claude-opus-5-5", out=30)]
        ),
    )
    assert _worker_usage(store, "fff") == {"claude-opus-5-5": _tokens(out=30)}


def test_worker_usage_for_a_fork_whose_parent_transcript_is_gone_is_unreadable(store):
    store.worker("fff", _fork_rows(SESSION, [_asst("f1", out=30)]))
    assert _worker_usage(store, "fff") == UsageUnreadable("fork-parent-unreadable")


@pytest.mark.parametrize("model", ["sonnet", "opus"])
def test_ordinary_dispatch_renders_a_plugin_scoped_agent_call_with_the_model_alias(model):
    d = ClaudeCodeHarness().worker_dispatch("executor", "ordinary", model)
    assert d == WorkerDispatch(
        kind="ordinary",
        role="executor",
        model=model,
        tool="Agent",
        arguments={"subagent_type": "craft:executor", "model": model},
        worker_id_field="agentId",
    )


def test_forked_dispatch_renders_a_fork_call_without_a_model():
    d = ClaudeCodeHarness().worker_dispatch("executor", "forked", None)
    assert d == WorkerDispatch(
        kind="forked",
        role="executor",
        model=None,
        tool="Agent",
        arguments={"subagent_type": "fork"},
        worker_id_field="agentId",
    )


def test_forked_dispatch_asked_for_a_model_is_unavailable_rather_than_dropping_the_model():
    assert ClaudeCodeHarness().worker_dispatch("executor", "forked", "opus") is None


def test_dispatch_of_an_unknown_kind_is_unavailable():
    assert ClaudeCodeHarness().worker_dispatch("executor", "teleported", "sonnet") is None


# -- the `trailhead worker` verbs ---------------------------------------------------------------


def _cli(args, env):
    from trailhead.cli import main

    old = sys.argv, sys.stdout, sys.stderr
    out, err = StringIO(), StringIO()
    try:
        sys.argv = ["trailhead", *args]
        sys.stdout, sys.stderr = out, err
        try:
            code = main()
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 0
    finally:
        sys.argv, sys.stdout, sys.stderr = old
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def cli_env(store, monkeypatch):
    (store.proj.parent).mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TRAILHEAD_CLAUDE_DIR", store.env["TRAILHEAD_CLAUDE_DIR"])
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    return store


def test_cli_dispatch_prints_the_rendered_call_with_sonnet_by_default(cli_env):
    code, out, _ = _cli(["worker", "dispatch", "--role", "executor", "--kind", "ordinary", "--json"], None)
    assert code == 0
    assert json.loads(out)["dispatch"]["arguments"] == {"subagent_type": "craft:executor", "model": "sonnet"}


@pytest.mark.parametrize("model", ["opus", "fable"])
def test_cli_dispatch_passes_another_model_only_when_named(cli_env, model):
    code, out, _ = _cli(
        ["worker", "dispatch", "--role", "executor", "--kind", "ordinary", "--model", model, "--json"], None
    )
    assert code == 0
    assert json.loads(out)["dispatch"]["arguments"]["model"] == model


def test_cli_dispatch_carries_an_effort_only_when_named(cli_env):
    code, out, _ = _cli(
        ["worker", "dispatch", "--role", "executor", "--kind", "ordinary", "--effort", "low", "--json"], None
    )
    assert code == 0
    dispatch = json.loads(out)["dispatch"]
    assert dispatch["arguments"] == {"subagent_type": "craft:executor", "model": "sonnet", "effort": "low"}
    assert dispatch["effort"] == "low"


def test_cli_forked_dispatch_takes_no_model(cli_env):
    code, out, _ = _cli(["worker", "dispatch", "--role", "executor", "--kind", "forked", "--json"], None)
    assert (code, json.loads(out)["dispatch"]["arguments"]) == (0, {"subagent_type": "fork"})
    code, out, err = _cli(
        ["worker", "dispatch", "--role", "executor", "--kind", "forked", "--model", "opus", "--json"], None
    )
    assert code != 0 and err.startswith("trailhead:") and "fork-takes-no-model" in err


@pytest.mark.parametrize(
    "extra,code_name",
    [
        (["--role", "nobody", "--kind", "ordinary"], "unknown-role"),
        (["--role", "executor", "--kind", "sideways"], "unknown-kind"),
        (["--role", "executor", "--kind", "ordinary", "--model", "haiku"], "unknown-model"),
        (["--role", "executor", "--kind", "ordinary", "--effort", "max"], "unknown-effort"),
        (["--role", "executor", "--kind", "forked", "--effort", "low"], "fork-takes-no-effort"),
    ],
)
def test_cli_dispatch_refuses_a_value_outside_the_allowlist_with_a_reason_code(cli_env, extra, code_name):
    code, out, err = _cli(["worker", "dispatch", *extra, "--json"], None)
    assert code != 0
    assert err.startswith("trailhead:") and code_name in err and "Traceback" not in err
    assert json.loads(out)["error"] == code_name


def test_cli_usage_prints_one_workers_per_model_totals(cli_env):
    cli_env.worker("aaa", [_asst("m1", out=3)])
    code, out, _ = _cli(["worker", "usage", "--worker", "aaa", "--json"], None)
    assert code == 0
    assert json.loads(out) == {"unreadable": False, "models": {"claude-sonnet-5-5": _tokens(out=3)}}


def test_cli_usage_prints_the_sessions_own_totals(cli_env):
    cli_env.operator([_asst("o1", out=8)])
    code, out, _ = _cli(["worker", "usage", "--session", "--json"], None)
    assert code == 0
    assert json.loads(out) == {
        "unreadable": False,
        "models": {"claude-sonnet-5-5": _tokens(out=8)},
        "session_id": SESSION,
    }


def test_cli_usage_of_a_session_with_no_transcript_still_prints_its_id(cli_env):
    code, out, _ = _cli(["worker", "usage", "--session", "--json"], None)
    assert code == 0
    assert json.loads(out) == {"unreadable": True, "reason": "session-transcript-missing", "session_id": SESSION}


def test_cli_usage_of_a_missing_worker_prints_an_unreadable_marker_not_zero(cli_env):
    code, out, _ = _cli(["worker", "usage", "--worker", "nope", "--json"], None)
    assert code == 0
    assert json.loads(out) == {"unreadable": True, "reason": "worker-transcript-missing"}


def test_cli_usage_refuses_a_worker_id_that_is_not_a_safe_name(cli_env):
    code, out, err = _cli(["worker", "usage", "--worker", "../x", "--json"], None)
    assert code != 0 and err.startswith("trailhead:") and "invalid-worker-id" in err
    assert json.loads(out)["error"] == "invalid-worker-id"


def test_cli_usage_without_a_session_id_in_the_environment_is_refused(cli_env, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    code, _, err = _cli(["worker", "usage", "--session", "--json"], None)
    assert code != 0 and "no-session-id" in err


def test_cli_harnesses_prints_the_registrys_names_and_aliases(cli_env):
    from trailhead.harness import _ALIASES, known_harness_names

    code, out, _ = _cli(["worker", "harnesses", "--json"], None)
    assert code == 0
    assert json.loads(out) == {"harnesses": known_harness_names(), "aliases": sorted(_ALIASES)}
    assert {"claude_code", "claude", "claude-code"} <= (
        set(json.loads(out)["harnesses"]) | set(json.loads(out)["aliases"])
    )


def test_cli_harnesses_without_json_is_refused_with_a_reason_code(cli_env):
    code, out, err = _cli(["worker", "harnesses"], None)
    assert code == 1 and err.startswith("trailhead: worker:") and "json-required" in err
    assert json.loads(out)["error"] == "json-required"


def _shipped_worker_agents():
    steps_files = sorted(
        (Path(__file__).resolve().parents[2] / "tools/craft/plugins/craft/skills").glob("*/steps.json")
    )
    pairs = [
        (f.parent.name, branch["agent"])
        for f in steps_files
        for step in json.loads(f.read_text())["steps"]
        if step.get("kind") == "worker"
        for branch in (step["branches"] if "branches" in step else [step])
    ]
    assert pairs, "no shipped steps.json names a worker step"
    return pairs


@pytest.mark.parametrize("ritual,agent", _shipped_worker_agents())
def test_cli_dispatch_accepts_every_agent_a_shipped_step_file_names(cli_env, ritual, agent):
    code, out, err = _cli(["worker", "dispatch", "--role", agent, "--kind", "ordinary", "--json"], None)
    assert (code, err) == (0, "")
    assert json.loads(out)["dispatch"]["arguments"]["subagent_type"] == f"craft:{agent}"


def _oneoff_role():
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "tools/craft/plugins/craft/scripts/worker_guard.py"
    spec = importlib.util.spec_from_file_location("_worker_guard_for_dispatch_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ONEOFF_ROLE


def test_cli_dispatch_accepts_the_role_the_run_engines_oneoff_starts(cli_env):
    role = _oneoff_role()
    code, out, err = _cli(["worker", "dispatch", "--role", role, "--kind", "ordinary", "--json"], None)
    assert (code, err) == (0, "")
    assert json.loads(out)["dispatch"]["arguments"]["subagent_type"] == f"craft:{role}"


# -- whether a worker is still running ---------------------------------------


def _meta(store, worker_id, doc):
    path = store.sub / f"agent-{worker_id}.meta.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return path


def _age(path, seconds):
    import os
    import time

    then = time.time() - seconds
    os.utime(path, (then, then))


@pytest.mark.parametrize(
    "meta,age,expected",
    [
        ({"agentType": "craft:slice-proposer", "finished": True}, 0, False),
        ({"agentType": "craft:slice-proposer"}, 0, True),
        ({"agentType": "craft:slice-proposer"}, 60 * 60, False),
        ("{not json", 0, None),
        (None, 0, None),
    ],
    ids=["finished", "running", "silent-past-the-window", "unreadable-meta", "no-meta"],
)
def test_worker_running_reads_the_finished_mark_and_ends_a_worker_silent_past_the_window(store, meta, age, expected):
    transcript = store.worker("aaa", [_asst("m1", out=1)])
    if meta is not None:
        _age(_meta(store, "aaa", meta), age)
    _age(transcript, age)
    assert ClaudeCodeHarness().worker_running(SESSION, "aaa", env=store.env) is expected


def test_worker_running_of_an_unsafe_worker_id_cannot_say(store):
    _meta(store, "aaa", {"agentType": "x"})
    assert ClaudeCodeHarness().worker_running(SESSION, "../aaa", env=store.env) is None


@pytest.mark.parametrize("finished,expected", [(False, True), (True, False)])
def test_cli_running_prints_whether_the_worker_is_still_running(cli_env, finished, expected):
    cli_env.worker("aaa", [_asst("m1", out=1)])
    _meta(cli_env, "aaa", {"agentType": "x", **({"finished": True} if finished else {})})
    code, out, _ = _cli(["worker", "running", "--worker", "aaa", "--json"], None)
    assert code == 0
    assert json.loads(out) == {"running": expected}


def test_cli_running_of_a_worker_it_cannot_see_prints_null(cli_env):
    code, out, _ = _cli(["worker", "running", "--worker", "nope", "--json"], None)
    assert (code, json.loads(out)) == (0, {"running": None})
