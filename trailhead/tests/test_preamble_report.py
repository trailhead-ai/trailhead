"""`scripts/preamble-report` run against synthetic subagent transcripts.

Each case writes the `subagents/agent-*.jsonl` and `.meta.json` files Claude Code writes,
under tmp_path, and runs the real script as a subprocess, asserting on exit code and output.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "preamble-report"

SENTINEL = "SENTINEL-CANARY-91c2"


def _usage(inp=0, create=0, read=0, out=0):
    return {
        "input_tokens": inp,
        "cache_creation_input_tokens": create,
        "cache_read_input_tokens": read,
        "output_tokens": out,
    }


def _asst(msg_id, usage, text="ok", ts="2026-11-10T10:00:00Z"):
    return {
        "type": "assistant",
        "timestamp": ts,
        "message": {"id": msg_id, "content": [{"type": "text", "text": text}], "usage": usage},
    }


def _user(text="prompt", ts="2026-11-10T10:00:00Z"):
    return {"type": "user", "timestamp": ts, "message": {"content": text}}


def _write_run(root, name, agent_type, rows, meta=True, raw_lines=(), meta_extra=None):
    d = root / "proj" / "sess" / "subagents"
    d.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r) for r in rows] + list(raw_lines)
    path = d / f"agent-{name}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if meta:
        body = {"agentType": agent_type, **(meta_extra or {})}
        (d / f"agent-{name}.meta.json").write_text(json.dumps(body), encoding="utf-8")
    return path


def _simple(root, name, agent_type, opening, ts="2026-11-10T10:00:00Z", **kw):
    return _write_run(
        root, name, agent_type, [_user(ts=ts), _asst("msg_" + name, _usage(read=opening), ts=ts)], **kw
    )


def _run(root, *args):
    return subprocess.run(
        [sys.executable, str(_SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )


def _json(r):
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def test_per_type_counts_and_medians_follow_the_openings(tmp_path):
    _simple(tmp_path, "a", "builder", 10_000)
    _simple(tmp_path, "b", "builder", 30_000)
    _simple(tmp_path, "c", "reviewer", 5_000)
    out = _json(_run(tmp_path, "--json"))["types"]
    assert out["builder"]["runs"] == 2
    assert out["builder"]["opening"]["median"] == 20_000
    assert out["reviewer"]["runs"] == 1
    assert out["reviewer"]["opening"]["median"] == 5_000


def test_text_table_prints_run_count_beside_each_median(tmp_path):
    _simple(tmp_path, "a", "builder", 10_000)
    _simple(tmp_path, "b", "builder", 30_000)
    r = _run(tmp_path)
    assert r.returncode == 0, r.stderr
    row = next(line for line in r.stdout.splitlines() if line.startswith("builder"))
    assert row.split()[1:3] == ["2", "20000"]


def test_opening_sums_input_cache_creation_and_cache_read(tmp_path):
    _write_run(tmp_path, "a", "builder", [_user(), _asst("m1", _usage(inp=3, create=100, read=7000))])
    out = _json(_run(tmp_path, "--json"))["types"]
    assert out["builder"]["opening"]["median"] == 7103


def test_quartiles_bracket_the_median(tmp_path):
    for i, v in enumerate([10_000, 20_000, 30_000, 40_000, 50_000]):
        _simple(tmp_path, str(i), "builder", v)
    o = _json(_run(tmp_path, "--json"))["types"]["builder"]["opening"]
    assert (o["p25"], o["median"], o["p75"]) == (20_000, 30_000, 40_000)


def test_call_split_over_rows_with_one_message_id_counts_once(tmp_path):
    rows = [
        _user(),
        _asst("m1", _usage(inp=1, create=500, read=9000, out=5)),
        _asst("m1", _usage(inp=2, create=500, read=9000, out=80)),
        _asst("m2", _usage(inp=1, create=0, read=9600, out=7)),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    t = _json(_run(tmp_path, "--json"))["types"]["builder"]
    assert t["opening"]["median"] == 9501
    assert t["calls"]["median"] == 2


def test_zero_usage_row_before_first_call_is_skipped(tmp_path):
    rows = [
        _user(),
        _asst("6f1d2c3e-aaaa-bbbb-cccc-000000000000", _usage()),
        _asst("m1", _usage(read=4000)),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    o = _json(_run(tmp_path, "--json"))["types"]["builder"]["opening"]
    assert o["median"] == 4000


def test_since_and_until_include_and_exclude_on_either_side_of_the_boundary(tmp_path):
    _simple(tmp_path, "old", "builder", 1000, ts="2026-11-01T23:59:59Z")
    _simple(tmp_path, "edge1", "builder", 2000, ts="2026-11-02T00:00:00Z")
    _simple(tmp_path, "edge2", "builder", 3000, ts="2026-11-30T23:59:59Z")
    _simple(tmp_path, "new", "builder", 4000, ts="2026-12-01T00:00:00Z")
    out = _json(_run(tmp_path, "--json", "--since", "2026-11-02", "--until", "2026-11-30"))
    assert out["types"]["builder"]["runs"] == 2
    assert out["types"]["builder"]["opening"]["median"] == 2500


def test_missing_meta_malformed_line_and_no_nonzero_call_are_counted_by_reason(tmp_path):
    _simple(tmp_path, "good", "builder", 8000)
    _simple(tmp_path, "nometa", "builder", 1, meta=False)
    _write_run(
        tmp_path, "badline", "builder", [_user(), _asst("m1", _usage(read=6000))], raw_lines=["{not json"]
    )
    _write_run(tmp_path, "nocall", "builder", [_user(), _asst("u-1", _usage())])
    out = _json(_run(tmp_path, "--json"))
    assert out["skipped"]["no-meta"] == 1
    assert out["skipped"]["malformed-line"] == 1
    assert out["skipped"]["no-usage-call"] == 1
    assert out["types"]["builder"]["runs"] == 2
    assert out["types"]["builder"]["opening"]["median"] == 7000


def test_skip_counts_cover_only_runs_inside_the_window(tmp_path):
    inside, outside = "2026-11-10T10:00:00Z", "2026-10-01T10:00:00Z"
    for name, ts in (("in", inside), ("out", outside)):
        _simple(tmp_path, "nometa-" + name, "builder", 1, ts=ts, meta=False)
        _write_run(
            tmp_path,
            "bad-" + name,
            "builder",
            [_user(ts=ts), _asst("m_" + name, _usage(read=6000), ts=ts)],
            raw_lines=["{not json"],
        )
    skipped = _json(_run(tmp_path, "--json", "--since", "2026-11-01", "--until", "2026-11-30"))["skipped"]
    assert skipped["no-meta"] == 1
    assert skipped["malformed-line"] == 1


def test_run_without_a_readable_timestamp_is_skipped_only_while_a_window_is_set(tmp_path):
    def untimed(ts_row):
        return {k: v for k, v in ts_row.items() if k != "timestamp"}

    _write_run(tmp_path, "none", "builder", [untimed(_user()), untimed(_asst("m1", _usage(read=1000)))])
    _write_run(
        tmp_path, "junk", "builder", [_user(ts="not-a-date"), _asst("m2", _usage(read=2000), ts="not-a-date")]
    )
    _simple(tmp_path, "dated", "builder", 4000)
    windowed = _json(_run(tmp_path, "--json", "--since", "2026-11-01"))
    assert windowed["skipped"]["no-timestamp"] == 2
    assert windowed["types"]["builder"]["runs"] == 1
    open_ended = _json(_run(tmp_path, "--json"))
    assert open_ended["skipped"]["no-timestamp"] == 0
    assert open_ended["types"]["builder"]["runs"] == 3


def test_skip_counts_print_on_the_first_line_of_the_text_report(tmp_path):
    _simple(tmp_path, "nometa", "builder", 1, meta=False)
    first = _run(tmp_path).stdout.splitlines()[0]
    assert "no-meta=1" in first


def test_transcript_text_never_reaches_output(tmp_path):
    rows = [
        _user(text=SENTINEL),
        {
            "type": "user",
            "timestamp": "2026-11-10T10:00:00Z",
            "message": {"content": [{"type": "tool_result", "content": SENTINEL}]},
        },
        {"type": "attachment", "attachment": {"type": SENTINEL, "content": SENTINEL}},
        _asst("m1", _usage(read=1000), text=SENTINEL),
    ]
    _write_run(tmp_path, "a", "builder", rows, meta_extra={"description": SENTINEL})
    _write_run(tmp_path, "b", "Bad Type " + SENTINEL, [_user(), _asst("m2", _usage(read=2000))])
    for args in ([], ["--json"]):
        r = _run(tmp_path, *args)
        assert r.returncode == 0, r.stderr
        assert SENTINEL not in r.stdout + r.stderr
    types = _json(_run(tmp_path, "--json"))["types"]
    assert set(types) == {"builder", "other"}


def test_unreadable_file_and_corrupt_line_are_skipped_without_path_or_error_text(tmp_path):
    _simple(tmp_path, "good", "builder", 8000)
    locked = _simple(tmp_path, "locked-agent-name-xyz", "builder", 1)
    locked.chmod(0)
    _write_run(
        tmp_path, "corrupt", "builder", [_user(), _asst("m1", _usage(read=6000))], raw_lines=['{"a": ']
    )
    try:
        r = _run(tmp_path, "--json")
        out = _json(r)
    finally:
        locked.chmod(0o644)
    assert out["skipped"]["unreadable-file"] == 1
    assert out["skipped"]["malformed-line"] == 1
    combined = r.stdout + r.stderr
    for leaked in ("locked-agent-name-xyz", str(tmp_path), "Permission", "Traceback", "Expecting"):
        assert leaked not in combined


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any directory")
def test_unreadable_directory_is_counted_as_an_unreadable_file(tmp_path):
    _simple(tmp_path, "good", "builder", 8000)
    locked = tmp_path / "proj" / "locked-dir-name-xyz"
    locked.mkdir()
    locked.chmod(0)
    try:
        r = _run(tmp_path, "--json")
        out = _json(r)
    finally:
        locked.chmod(0o755)
    assert out["skipped"]["unreadable-file"] == 1
    assert out["types"]["builder"]["runs"] == 1
    assert "locked-dir-name-xyz" not in r.stdout + r.stderr


def test_symlinked_transcript_is_not_followed(tmp_path):
    real = _simple(tmp_path / "elsewhere", "a", "builder", 5000)
    d = tmp_path / "proj" / "sess" / "subagents"
    d.mkdir(parents=True)
    (d / "agent-link.jsonl").symlink_to(real)
    (d / "agent-link.meta.json").write_text('{"agentType": "builder"}')
    out = _json(_run(tmp_path / "proj", "--json"))
    assert out["types"] == {}


_LINE_CAP = 64 * 1024 * 1024


def _run_with_first_line(root, name, first_line):
    d = root / "proj" / "sess" / "subagents"
    d.mkdir(parents=True)
    (d / f"agent-{name}.jsonl").write_text(
        first_line + "\n" + json.dumps(_asst("m1", _usage(read=10_000))) + "\n", encoding="utf-8"
    )
    (d / f"agent-{name}.meta.json").write_text('{"agentType": "builder"}', encoding="utf-8")
    return _json(_run(root, "--json"))


def test_a_line_over_the_cap_is_one_malformed_line_and_a_line_at_the_cap_is_read(tmp_path):
    def prompt_line(size):
        return json.dumps(_prompt(size))

    at = _run_with_first_line(tmp_path / "a", "at", prompt_line(_LINE_CAP))
    assert at["skipped"]["malformed-line"] == 0
    assert at["types"]["builder"]["opening_parts"]["tokens"]["user_prompt"]["median"] == _LINE_CAP // 4
    for extra in (1, 1000):
        over = _run_with_first_line(tmp_path / f"over{extra}", "over", prompt_line(_LINE_CAP + extra))
        assert over["skipped"]["malformed-line"] == 1
        assert "user_prompt" not in over["types"]["builder"]["opening_parts"]["tokens"]
        assert over["types"]["builder"]["runs"] == 1


def _load_script():
    loader = importlib.machinery.SourceFileLoader("preamble_report_under_test", str(_SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


def test_parse_run_refuses_a_transcript_that_is_a_symlink_or_a_fifo_without_blocking(tmp_path):
    script = _load_script()
    real = _simple(tmp_path / "elsewhere", "a", "builder", 5000)
    link = tmp_path / "agent-link.jsonl"
    link.symlink_to(real)
    fifo = tmp_path / "agent-fifo.jsonl"
    os.mkfifo(fifo)
    signal.signal(signal.SIGALRM, lambda *_: pytest.fail("opening a transcript blocked"))
    signal.alarm(10)
    try:
        for path in (link, fifo):
            with pytest.raises(OSError):
                script.parse_run(path)
        assert script.parse_run(real).calls
    finally:
        signal.alarm(0)


def test_missing_root_exits_two_with_a_clean_message(tmp_path):
    r = _run(tmp_path / "absent")
    assert r.returncode == 2
    assert r.stderr.startswith("preamble-report:")
    assert "Traceback" not in r.stderr
    assert str(tmp_path) not in r.stderr


def test_a_lone_run_without_a_nonzero_usage_call_leaves_no_agent_types(tmp_path):
    _write_run(tmp_path, "nocall", "builder", [_user(), _asst("u-1", _usage())])
    out = _json(_run(tmp_path, "--json"))
    assert out["types"] == {}
    assert out["skipped"]["no-usage-call"] == 1


def _padded(row, size, path):
    """Pad the string at `path` inside row so its serialized line is exactly `size` characters."""
    holder = row
    for key in path[:-1]:
        holder = holder[key]
    holder[path[-1]] = ""
    gap = size - len(json.dumps(row))
    assert gap >= 0
    holder[path[-1]] = "x" * gap
    return row


def _attachment(kind, size):
    return _padded({"type": "attachment", "attachment": {"type": kind, "content": ""}}, size, ["attachment", "content"])


def _rendered_attachment(kind, rendered_size, copies=2):
    """An attachment row in the real shape: the model-visible text under `rendered`, plus copies in the payload."""
    text = "x" * rendered_size
    payload = {"type": kind, "content": text, "contentWithoutServedSkills": text}
    if copies == 1:
        del payload["contentWithoutServedSkills"]
    return {
        "type": "attachment",
        "attachment": payload,
        "rendered": [{"content": text}],
        "renderedRole": "system",
    }


def _tool_result(size):
    return _padded(
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": ""}]}},
        size,
        ["message", "content", 0, "content"],
    )


def _prompt(size):
    return _padded({"type": "user", "message": {"content": ""}}, size, ["message", "content"])


def _turn_run(root, name, rows_before=(), rows_between=(), t1=None, t2=None, agent_type="builder"):
    t1 = t1 if t1 is not None else _usage(read=10_000)
    t2 = t2 if t2 is not None else _usage(read=14_000)
    rows = [*rows_before, _asst("m1", t1), *rows_between, _asst("m2", t2)]
    return _write_run(root, name, agent_type, rows)


def _type(root, agent_type="builder"):
    return _json(_run(root, "--json"))["types"][agent_type]


RESIDUAL = "not in transcript rows"


def test_growth_parts_split_by_estimated_size_and_residual_closes_to_the_measured_growth(tmp_path):
    between = [_attachment("agent_listing_delta", 1200), _tool_result(400)]
    _turn_run(tmp_path, "a", rows_between=between, t1=_usage(read=10_000), t2=_usage(read=14_000))
    t = _type(tmp_path)
    parts = t["growth_parts"]["tokens"]
    assert parts["agent_listing_delta"]["median"] == 3 * parts["tool_results"]["median"]
    assert parts["agent_listing_delta"]["median"] == 300
    est = sum(p["median"] for name, p in parts.items() if name != RESIDUAL)
    assert parts[RESIDUAL]["median"] == t["growth"]["median"] - est
    assert t["growth"]["median"] == 4000


def test_changing_attachment_size_changes_the_split_and_turn_two_usage_changes_growth(tmp_path):
    _turn_run(tmp_path, "a", rows_between=[_attachment("agent_listing_delta", 1200)])
    first = _type(tmp_path)
    _turn_run(tmp_path, "a", rows_between=[_attachment("agent_listing_delta", 2400)], t2=_usage(read=17_000))
    second = _type(tmp_path)
    assert first["growth_parts"]["tokens"]["agent_listing_delta"]["median"] == 300
    assert second["growth_parts"]["tokens"]["agent_listing_delta"]["median"] == 600
    assert first["growth"]["median"] == 4000
    assert second["growth"]["median"] == 7000


def test_no_rows_between_turns_reports_whole_growth_as_residual(tmp_path):
    _turn_run(tmp_path, "a", t1=_usage(read=10_000), t2=_usage(read=12_500))
    t = _type(tmp_path)
    parts = t["growth_parts"]["tokens"]
    assert t["growth"]["median"] == 2500
    assert set(parts) <= {RESIDUAL, "turn_1_output"}
    est = sum(p["median"] for name, p in parts.items() if name != RESIDUAL)
    assert parts[RESIDUAL]["median"] == 2500 - est


def test_residual_may_be_negative_and_is_printed_as_is(tmp_path):
    _turn_run(tmp_path, "a", rows_between=[_attachment("agent_listing_delta", 8000)], t2=_usage(read=10_500))
    assert _type(tmp_path)["growth_parts"]["tokens"][RESIDUAL]["median"] == -1562
    stdout = _run(tmp_path).stdout
    growth_line = next(line for line in stdout.splitlines() if "growth parts" in line)
    assert f"{RESIDUAL}=-1562" in growth_line


def test_shrunk_run_is_counted_and_left_out_of_growth_medians(tmp_path):
    _turn_run(tmp_path, "grow", t1=_usage(read=10_000), t2=_usage(read=13_000))
    _turn_run(tmp_path, "shrink", t1=_usage(read=20_000), t2=_usage(read=5_000))
    t = _type(tmp_path)
    assert t["turn2"]["shrunk"] == 1
    assert t["turn2"]["runs"] == 2
    assert t["growth"]["median"] == 3000
    assert t["growth"]["runs"] == 1


def test_opening_parts_include_skill_listing_only_when_the_attachment_precedes_turn_one(tmp_path):
    _turn_run(tmp_path, "with", rows_before=[_prompt(400), _attachment("skill_listing", 2000)])
    _turn_run(tmp_path, "without", rows_before=[_prompt(400)], agent_type="reviewer")
    with_skill = _type(tmp_path)["opening_parts"]["tokens"]
    without = _type(tmp_path, "reviewer")["opening_parts"]["tokens"]
    assert with_skill["skill_listing"]["median"] == 500
    assert with_skill["user_prompt"]["median"] == 100
    assert "skill_listing" not in without


def test_attachment_with_rendered_text_is_sized_from_that_text_not_its_copies(tmp_path):
    seen = []
    for i, copies in enumerate((1, 2)):
        root = tmp_path / str(i)
        root.mkdir()
        _turn_run(root, "a", rows_before=[_rendered_attachment("skill_listing", 2000, copies)])
        seen.append(_type(root)["opening_parts"]["tokens"]["skill_listing"]["median"])
    assert seen == [500, 500]


def test_rendered_text_of_several_messages_adds_up_and_a_row_without_it_uses_its_line(tmp_path):
    row = _rendered_attachment("queued_command", 800)
    row["rendered"].append({"content": "y" * 400})
    _turn_run(tmp_path, "a", rows_before=[row, _attachment("hook_success", 1200)])
    parts = _type(tmp_path)["opening_parts"]["tokens"]
    assert parts["queued_command"]["median"] == 300
    assert parts["hook_success"]["median"] == 300


def _bookkeeping(kind, size):
    return _padded({"type": kind, "payload": ""}, size, ["payload"])


def test_opening_parts_ignore_bookkeeping_rows_that_are_not_model_input(tmp_path):
    seen = []
    for i, size in enumerate((3000, 90_000)):
        root = tmp_path / str(i)
        root.mkdir()
        _turn_run(root, "a", rows_before=[_prompt(400), _bookkeeping("api-request-blob", size)])
        parts = _type(root)["opening_parts"]["tokens"]
        seen.append({n: p["median"] for n, p in parts.items() if n != RESIDUAL})
        assert parts["user_prompt"]["median"] == 100
        assert parts[RESIDUAL]["median"] == 10_000 - 100
    assert seen[0] == seen[1] == {"user_prompt": 100}


def test_growth_parts_ignore_bookkeeping_rows_that_are_not_model_input(tmp_path):
    seen = []
    for i, size in enumerate((3000, 90_000)):
        root = tmp_path / str(i)
        root.mkdir()
        _turn_run(root, "a", rows_between=[_tool_result(400), _bookkeeping("api-request-shape", size)])
        parts = _type(root)["growth_parts"]["tokens"]
        seen.append({n: p["median"] for n, p in parts.items() if n != RESIDUAL})
        assert parts["tool_results"]["median"] == 100
        assert parts[RESIDUAL]["median"] == 4000 - sum(seen[-1].values())
    assert seen[0] == seen[1]
    assert "api-request-shape" not in seen[0]


def test_single_call_run_reports_opening_and_no_turn_two(tmp_path):
    _simple(tmp_path, "one", "builder", 9000)
    _turn_run(tmp_path, "two", t1=_usage(read=10_000), t2=_usage(read=11_000))
    t = _type(tmp_path)
    assert t["runs"] == 2
    assert t["turn2"]["no_turn_2"] == 1
    assert t["turn2"]["runs"] == 1
    assert t["growth"]["runs"] == 1
    assert t["growth"]["median"] == 1000


def test_zero_usage_calls_between_turns_do_not_become_turn_two_and_their_virtual_results_are_no_part(tmp_path):
    inner_result = {**_tool_result(4000), "isVirtual": True}
    rows = [
        _user(),
        _asst("m1", _usage(read=10_000)),
        _asst("repl-inner", _usage()),
        inner_result,
        _tool_result(800),
        _asst("m2", _usage(read=12_000)),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    t = _type(tmp_path)
    assert t["growth"]["median"] == 2000
    assert t["growth_parts"]["tokens"]["tool_results"]["median"] == 200


def test_text_report_labels_part_figures_as_estimates(tmp_path):
    _turn_run(tmp_path, "a", rows_between=[_attachment("agent_listing_delta", 1200)])
    out = _run(tmp_path).stdout
    assert "estimate" in out
    assert "agent_listing_delta" in out
    assert _json(_run(tmp_path, "--json"))["types"]["builder"]["growth_parts"]["estimated"] is True


def test_growth_uses_only_the_second_call_and_the_rows_between_turns_one_and_two(tmp_path):
    rows = [
        _prompt(400),
        _asst("m1", _usage(read=10_000)),
        _tool_result(800),
        _asst("m2", _usage(read=12_000)),
        _tool_result(4000),
        _asst("m3", _usage(read=30_000)),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    t = _type(tmp_path)
    assert t["growth"]["median"] == 2000
    assert t["growth_parts"]["tokens"]["tool_results"]["median"] == 200
    assert "user_prompt" not in t["growth_parts"]["tokens"]


def test_opening_parts_leave_out_rows_written_after_turn_one(tmp_path):
    rows = [
        _prompt(400),
        _asst("m1", _usage(read=10_000)),
        _attachment("skill_listing", 2000),
        _asst("m2", _usage(read=11_000)),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    t = _type(tmp_path)
    assert "skill_listing" not in t["opening_parts"]["tokens"]
    assert t["growth_parts"]["tokens"]["skill_listing"]["median"] == 500


def _ending(root, name, final_text, agent_type="builder", earlier_text="working"):
    return _write_run(
        root,
        name,
        agent_type,
        [
            _user(),
            _asst("e_" + name, _usage(read=9000), text=earlier_text),
            _asst("f_" + name, _usage(read=9500), text=final_text),
        ],
    )


def _outcomes(root, agent_type="builder"):
    return _type(root, agent_type)["outcomes"]


def test_final_messages_classify_into_blocked_needs_context_done_and_unknown(tmp_path):
    _ending(tmp_path, "a", "Summary.\nStatus: BLOCKED\nfiles: 1")
    _ending(tmp_path, "b", "NEEDS_CONTEXT: missing file")
    _ending(tmp_path, "c", "Status: DONE_WITH_CONCERNS")
    _ending(tmp_path, "d", "I finished the work and all looks fine.")
    o = _outcomes(tmp_path)
    assert (o["blocked"], o["needs_context"], o["done"], o["unknown"]) == (1, 1, 1, 1)
    assert o["blocked_or_needs_context"] == {"count": 2, "share_all": 0.5, "share_classified": 2 / 3}


def test_leading_blocked_token_classifies_as_blocked(tmp_path):
    _ending(tmp_path, "a", "BLOCKED: cannot reach the registry")
    assert _outcomes(tmp_path)["blocked"] == 1


def test_status_is_read_from_the_last_text_not_an_earlier_one(tmp_path):
    _ending(tmp_path, "a", "Status: DONE", earlier_text="Status: BLOCKED")
    o = _outcomes(tmp_path)
    assert (o["done"], o["blocked"]) == (1, 0)


def test_earlier_status_does_not_classify_a_final_message_without_one(tmp_path):
    _ending(tmp_path, "a", "all finished", earlier_text="Status: BLOCKED")
    o = _outcomes(tmp_path)
    assert (o["unknown"], o["blocked"]) == (1, 0)


def test_unknown_runs_count_in_all_runs_share_but_not_classified_share(tmp_path):
    _ending(tmp_path, "a", "Status: BLOCKED")
    _ending(tmp_path, "b", "Status: DONE")
    _ending(tmp_path, "c", "no status here")
    _ending(tmp_path, "d", "none either")
    t = _type(tmp_path)
    o = t["outcomes"]
    assert t["runs"] == 4
    assert o["unknown"] == 2
    assert o["blocked_or_needs_context"]["share_all"] == 0.25
    assert o["blocked_or_needs_context"]["share_classified"] == 0.5
    assert o["unknown_share"] == 0.5


def test_text_report_shows_both_shares_and_the_unknown_count_on_one_line(tmp_path):
    _ending(tmp_path, "a", "Status: BLOCKED")
    _ending(tmp_path, "b", "Status: DONE")
    _ending(tmp_path, "c", "no status here")
    _ending(tmp_path, "d", "none either")
    line = next(x for x in _run(tmp_path).stdout.splitlines() if "blocked+needs_context" in x)
    assert "1/4" in line and "1/2" in line and "unknown 2/4" in line


def test_run_with_only_unknown_outcomes_has_no_classified_share(tmp_path):
    _ending(tmp_path, "a", "no status")
    o = _outcomes(tmp_path)
    assert o["blocked_or_needs_context"]["share_classified"] is None
    assert o["blocked_or_needs_context"]["share_all"] == 0.0
    assert "-" in next(x for x in _run(tmp_path).stdout.splitlines() if "blocked+needs_context" in x)


def test_last_message_split_over_two_rows_with_one_id_is_read_whole(tmp_path):
    rows = [
        _user(),
        _asst("m1", _usage(read=9000), text="working"),
        _asst("m2", _usage(read=9500, out=5), text="Status: BLOCKED"),
        _asst("m2", _usage(read=9500, out=50), text="Summary of the work."),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    assert _outcomes(tmp_path)["blocked"] == 1


def test_leading_token_of_a_split_last_message_is_read_from_its_first_row(tmp_path):
    rows = [
        _user(),
        _asst("m1", _usage(read=9000), text="working"),
        _asst("m2", _usage(read=9500, out=5), text="NEEDS_CONTEXT: need the spec"),
        _asst("m2", _usage(read=9500, out=50), text="more detail"),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    assert _outcomes(tmp_path)["needs_context"] == 1


def test_blocked_reason_text_never_appears_in_output(tmp_path):
    _ending(tmp_path, "a", "BLOCKED: " + SENTINEL)
    _ending(tmp_path, "b", "Status: NEEDS_CONTEXT\nreason " + SENTINEL)
    _ending(tmp_path, "c", "free prose " + SENTINEL)
    r = _run(tmp_path)
    j = _run(tmp_path, "--json")
    assert SENTINEL not in r.stdout + r.stderr + j.stdout + j.stderr
    assert _outcomes(tmp_path)["blocked"] == 1


def _handback(msg_id, usage, message, ts="2026-11-10T10:00:00Z"):
    return {
        "type": "assistant",
        "timestamp": ts,
        "message": {
            "id": msg_id,
            "content": [{"type": "tool_use", "name": "SubagentHandback", "input": {"message": message}}],
            "usage": usage,
        },
    }


def _handback_run(root, name, message, agent_type="builder"):
    rows = [_user(), _asst("e_" + name, _usage(read=9000)), _handback("h_" + name, _usage(read=9500), message)]
    return _write_run(root, name, agent_type, rows)


def test_run_ending_with_a_handback_tool_call_is_classified_by_its_status_line(tmp_path):
    _handback_run(tmp_path, "a", "Summary.\nStatus: BLOCKED\nfiles: 1")
    _handback_run(tmp_path, "b", "Status: DONE")
    _handback_run(tmp_path, "c", "NEEDS_CONTEXT: missing file")
    o = _outcomes(tmp_path)
    assert (o["blocked"], o["done"], o["needs_context"], o["unknown"]) == (1, 1, 1, 0)


def test_handback_message_replaces_an_earlier_text_status(tmp_path):
    rows = [
        _user(),
        _asst("m1", _usage(read=9000), text="Status: DONE"),
        _handback("m2", _usage(read=9500), "Status: BLOCKED"),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    o = _outcomes(tmp_path)
    assert (o["blocked"], o["done"]) == (1, 0)


def test_non_string_handback_message_is_ignored(tmp_path):
    rows = [
        _user(),
        _asst("m1", _usage(read=9000), text="Status: DONE"),
        _handback("m2", _usage(read=9500), {"nested": "Status: BLOCKED"}),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    o = _outcomes(tmp_path)
    assert (o["done"], o["blocked"]) == (1, 0)


def test_zero_usage_row_text_is_not_taken_as_the_final_message(tmp_path):
    rows = [
        _user(),
        _asst("m1", _usage(read=9000), text="Status: DONE"),
        _asst("inner", _usage(), text="Status: BLOCKED"),
        _handback("inner2", _usage(), "Status: BLOCKED"),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    o = _outcomes(tmp_path)
    assert (o["done"], o["blocked"]) == (1, 0)


def test_handback_message_text_never_appears_in_output(tmp_path):
    _handback_run(tmp_path, "a", "Status: BLOCKED\nreason " + SENTINEL)
    _handback_run(tmp_path, "b", "free prose " + SENTINEL)
    r = _run(tmp_path)
    j = _run(tmp_path, "--json")
    assert SENTINEL not in r.stdout + r.stderr + j.stdout + j.stderr
    assert _outcomes(tmp_path)["blocked"] == 1


def test_prompt_snapshot_attachments_are_not_parts_and_fall_into_the_residual(tmp_path):
    _turn_run(
        tmp_path,
        "a",
        rows_before=[_prompt(400), _attachment("prompt_snapshot", 8000)],
        rows_between=[_attachment("prompt_snapshot", 8000), _tool_result(400)],
    )
    t = _type(tmp_path)
    opening = t["opening_parts"]["tokens"]
    growth = t["growth_parts"]["tokens"]
    assert "prompt_snapshot" not in opening and "prompt_snapshot" not in growth
    assert opening[RESIDUAL]["median"] == 10_000 - 100
    assert growth[RESIDUAL]["median"] == 4000 - 100 - growth["turn_1_output"]["median"]


def test_nested_memory_is_estimated_from_one_copy_of_the_memory(tmp_path):

    def memory_row(n):
        inner = {"path": "p", "type": "Project", "content": "m" * n, "rawContent": "m" * n}
        return {"type": "attachment", "attachment": {"type": "nested_memory", "path": "p", "content": inner}}

    _turn_run(tmp_path, "a", rows_before=[memory_row(4000)])
    _turn_run(tmp_path, "b", rows_before=[memory_row(400)], agent_type="reviewer")
    assert _type(tmp_path)["opening_parts"]["tokens"]["nested_memory"]["median"] == 1000
    assert _type(tmp_path, "reviewer")["opening_parts"]["tokens"]["nested_memory"]["median"] == 100


_DEEP = "[" * 200_000

def test_deeply_nested_transcript_line_is_a_malformed_line_not_a_crash(tmp_path):
    _write_run(tmp_path, "a", "builder", [_user(), _asst("m1", _usage(read=6000))], raw_lines=[_DEEP])
    r = _run(tmp_path, "--json")
    out = _json(r)
    assert "Traceback" not in r.stderr
    assert out["skipped"]["malformed-line"] == 1
    assert out["types"]["builder"]["runs"] == 1


def test_deeply_nested_meta_file_counts_as_no_meta_not_a_crash(tmp_path):
    path = _simple(tmp_path, "a", "builder", 5000)
    path.with_name("agent-a.meta.json").write_text(_DEEP, encoding="utf-8")
    r = _run(tmp_path, "--json")
    out = _json(r)
    assert "Traceback" not in r.stderr
    assert out["skipped"]["no-meta"] == 1


def test_implausibly_large_token_count_is_not_a_number_and_does_not_crash_the_report(tmp_path):
    _write_run(tmp_path, "a", "builder", [_user(), _asst("m1", _usage(inp=10**400, read=1000))])
    _simple(tmp_path, "b", "builder", 3000)
    r = _run(tmp_path, "--json")
    out = _json(r)
    assert "Traceback" not in r.stderr
    assert out["types"]["builder"]["opening"]["median"] == 2000


def test_token_count_is_accepted_up_to_two_to_the_53_and_ignored_beyond(tmp_path):
    _simple(tmp_path, "edge", "builder", 2**53)
    _simple(tmp_path, "over", "reviewer", 2**53 + 1)
    out = _json(_run(tmp_path, "--json"))
    assert out["types"]["builder"]["opening"]["median"] == 2**53
    assert "reviewer" not in out["types"]
    assert out["skipped"]["no-usage-call"] == 1


def test_fifo_meta_file_counts_as_no_meta_and_does_not_hang(tmp_path):
    path = _simple(tmp_path, "a", "builder", 5000, meta=False)
    os.mkfifo(path.with_name("agent-a.meta.json"))
    out = _json(_run(tmp_path, "--json"))
    assert out["skipped"]["no-meta"] == 1
    assert out["types"] == {}


def test_symlinked_meta_file_is_not_followed(tmp_path):
    path = _simple(tmp_path / "proj", "a", "builder", 5000, meta=False)
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text('{"agentType": "builder"}')
    path.with_name("agent-a.meta.json").symlink_to(elsewhere)
    out = _json(_run(tmp_path / "proj", "--json"))
    assert out["skipped"]["no-meta"] == 1
    assert out["types"] == {}


def test_meta_file_larger_than_the_read_cap_counts_as_no_meta(tmp_path):
    _simple(tmp_path, "big", "builder", 5000, meta_extra={"description": "x" * 2_000_000})
    _simple(tmp_path, "ok", "reviewer", 5000, meta_extra={"description": "x" * 10_000})
    out = _json(_run(tmp_path, "--json"))
    assert out["skipped"]["no-meta"] == 1
    assert set(out["types"]) == {"reviewer"}


def test_attachment_type_ending_in_a_newline_is_counted_as_other_attachment(tmp_path):
    _turn_run(tmp_path, "a", rows_before=[_attachment("skill_listing\n", 2000)])
    parts = _type(tmp_path)["opening_parts"]["tokens"]
    assert "other_attachment" in parts
    assert not any(name.endswith("\n") for name in parts)


def test_agent_type_ending_in_a_newline_is_counted_as_other(tmp_path):
    _simple(tmp_path, "a", "builder\n", 5000)
    assert set(_json(_run(tmp_path, "--json"))["types"]) == {"other"}
