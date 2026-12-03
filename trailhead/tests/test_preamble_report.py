"""`scripts/preamble-report` run against synthetic subagent transcripts.

Each case writes the `subagents/agent-*.jsonl` and `.meta.json` files Claude Code writes,
under tmp_path, and runs the real script as a subprocess, asserting on exit code and output.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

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
        env={k: v for k, v in os.environ.items()},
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


def test_symlinked_transcript_is_not_followed(tmp_path):
    real = _simple(tmp_path / "elsewhere", "a", "builder", 5000)
    d = tmp_path / "proj" / "sess" / "subagents"
    d.mkdir(parents=True)
    (d / "agent-link.jsonl").symlink_to(real)
    (d / "agent-link.meta.json").write_text('{"agentType": "builder"}')
    out = _json(_run(tmp_path / "proj", "--json"))
    assert out["types"] == {}


def test_missing_root_exits_two_with_a_clean_message(tmp_path):
    r = _run(tmp_path / "absent")
    assert r.returncode == 2
    assert r.stderr.startswith("preamble-report:")
    assert "Traceback" not in r.stderr
    assert str(tmp_path) not in r.stderr


def test_a_run_with_no_nonzero_call_is_the_only_run_reports_empty_types(tmp_path):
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
    t = _type(tmp_path)
    assert t["growth_parts"]["tokens"][RESIDUAL]["median"] == 500 - 2000 - t["growth_parts"]["tokens"].get(
        "turn_1_output", {"median": 0}
    )["median"]
    assert "-" in next(line for line in _run(tmp_path).stdout.splitlines() if "growth parts" in line and RESIDUAL in line)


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


def test_single_call_run_reports_opening_and_no_turn_two(tmp_path):
    _simple(tmp_path, "one", "builder", 9000)
    _turn_run(tmp_path, "two", t1=_usage(read=10_000), t2=_usage(read=11_000))
    t = _type(tmp_path)
    assert t["runs"] == 2
    assert t["turn2"]["no_turn_2"] == 1
    assert t["turn2"]["runs"] == 1
    assert t["growth"]["runs"] == 1
    assert t["growth"]["median"] == 1000


def test_zero_usage_calls_between_turns_do_not_become_turn_two(tmp_path):
    rows = [
        _user(),
        _asst("m1", _usage(read=10_000)),
        _asst("repl-inner", _usage()),
        _tool_result(400),
        _asst("m2", _usage(read=12_000)),
    ]
    _write_run(tmp_path, "a", "builder", rows)
    t = _type(tmp_path)
    assert t["growth"]["median"] == 2000
    assert t["growth_parts"]["tokens"]["tool_results"]["median"] == 100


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
    rows = [_prompt(400), _asst("m1", _usage(read=10_000)), _attachment("skill_listing", 2000), _asst("m2", _usage(read=11_000))]
    _write_run(tmp_path, "a", "builder", rows)
    t = _type(tmp_path)
    assert "skill_listing" not in t["opening_parts"]["tokens"]
    assert t["growth_parts"]["tokens"]["skill_listing"]["median"] == 500
