"""Tests for the craft event format and its reader.

The format is a CloudEvents 1.0 envelope with a closed `data` field list per
kind; the reader returns the events it can trust and reports every line it
could not, so a caller can fail closed.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import criterion_gate  # noqa: E402
import events  # noqa: E402

SCRIPT = SCRIPTS / "events.py"

# The longest real spec and task names in the trailhead vault when the format
# was written; the scrub rewrites long unbroken runs, so real length is the input.
LONGEST_SPEC = (
    "docket-entries-can-depend-on-other-entries-in-the-same-list-and-the-docket-keeps-"
    "them-below-what-they-wait-on"
)
LONGEST_TASK = (
    "security-finding-at-tools-lore-plugins-lore-lore-cli-task-py-148-tools-lore-plugins-"
    "lore-lore-cli-task-py-44-tools-lore-plugins-lore-lore-search-engine-py-391-ref-31072b09"
)

DATA_BY_KIND = {
    "run-opened": {"repokey": "trailhead-ai-trailhead"},
    "step-entered": {},
    "attempt-started": {},
    "attempt-verdict": {
        "verdict": "valid",
        "reason": "criteria-met",
        "reportpath": "reports/step-3-attempt-2.md",
        "reportsha": events.short_hash(b"a full report body"),
    },
    "run-closed": {"outcome": "completed"},
}


def _build(kind, data=None, **over):
    fields = dict(
        host="tom-laptop",
        runid="run-20261204t230000z-a1b2c3",
        workspace="trailhead/engine",
        session="3f2b8c1e-5a47-4d0e-9b6a-2c1d7e8f9a0b",
        ritual="slice",
        step="build",
        seq=1,
        branch="slice-runs-on-the-run-engine-with-a-session-that-only-decides",
        attempt=1,
        spec=LONGEST_SPEC,
        task=LONGEST_TASK,
        sinceprevms=None,
    )
    fields.update(over)
    return events.build_event(kind, DATA_BY_KIND[kind] if data is None else data, **fields)


def _write_events(path: Path, *evs, tail: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(events.serialize(e) + "\n" for e in evs) + tail)


@pytest.mark.parametrize("kind", sorted(DATA_BY_KIND))
def test_real_length_values_survive_the_credential_scrub_unchanged(kind):
    line = events.serialize(_build(kind))
    assert criterion_gate.scrub_credential_shaped(line) == line


def test_reserved_usage_shape_survives_the_credential_scrub_unchanged():
    line = json.dumps({"usage": {"in": 1200, "out": 345}})
    assert criterion_gate.scrub_credential_shaped(line) == line


@pytest.mark.parametrize(
    "key", ["tokens", "Token", "api_secret", "secrets", "passwd", "Password", "apikey", "myAPIKEY"]
)
def test_a_key_the_scrub_would_rewrite_is_refused_naming_the_key(key):
    with pytest.raises(events.EventError) as err:
        _build("run-opened", {"repokey": "r", key: 5})
    assert err.value.reason == f"forbidden-key:{key}"


@pytest.mark.parametrize("kind", sorted(DATA_BY_KIND))
def test_an_extra_data_field_is_refused_naming_the_field(kind):
    with pytest.raises(events.EventError) as err:
        _build(kind, {**DATA_BY_KIND[kind], "extra": "x"})
    assert err.value.reason == "unknown-field:extra"


@pytest.mark.parametrize(
    "kind, field, value",
    [
        ("run-opened", "repokey", "the operator said to retry this"),
        ("run-opened", "repokey", "has\nnewline"),
        ("run-opened", "repokey", 7),
        ("attempt-verdict", "verdict", "mostly-fine"),
        ("attempt-verdict", "verdict", "pass"),
        ("attempt-verdict", "verdict", "fail"),
        ("attempt-verdict", "reason", "the tests did not pass"),
        ("attempt-verdict", "reason", 7),
        ("attempt-verdict", "reportsha", "0123456789abcdef0"),
        ("attempt-verdict", "reportsha", "0123456789ABCDEF"),
        ("attempt-verdict", "reportpath", "/etc/passwd"),
        ("attempt-verdict", "reportpath", "../outside.md"),
        ("attempt-verdict", "reportpath", "reports/a b.md"),
        ("run-closed", "outcome", "done, mostly"),
    ],
)
def test_a_free_text_or_out_of_shape_value_is_refused_naming_the_field(kind, field, value):
    data = {**DATA_BY_KIND[kind], field: value}
    with pytest.raises(events.EventError) as err:
        _build(kind, data)
    assert err.value.reason == f"bad-value:{field}"


@pytest.mark.parametrize("verdict", ["valid", "failed", "interrupted"])
def test_each_verdict_the_run_directory_names_is_accepted(verdict):
    event = _build("attempt-verdict", {**DATA_BY_KIND["attempt-verdict"], "verdict": verdict})
    assert event["data"]["verdict"] == verdict


def test_an_attempt_verdict_without_a_reason_is_refused_naming_the_field():
    data = {k: v for k, v in DATA_BY_KIND["attempt-verdict"].items() if k != "reason"}
    with pytest.raises(events.EventError) as err:
        _build("attempt-verdict", data)
    assert err.value.reason == "missing-field:reason"


def test_an_attempt_verdict_carries_its_reason_code_through_the_reader(tmp_path):
    ev = _build("attempt-verdict", {**DATA_BY_KIND["attempt-verdict"], "reason": "criteria-unmet"})
    _write_events(tmp_path / "events" / "h" / "a.jsonl", ev)

    got, skips = events.read_events(tmp_path)

    assert skips == []
    assert got[0]["data"]["reason"] == "criteria-unmet"


def test_a_required_data_field_that_is_missing_is_refused_naming_the_field():
    with pytest.raises(events.EventError) as err:
        _build("run-opened", {})
    assert err.value.reason == "missing-field:repokey"


@pytest.mark.parametrize(
    "over, reason",
    [
        ({"seq": "3"}, "bad-value:seq"),
        ({"attempt": True}, "bad-value:attempt"),
        ({"workspace": "/abs/path/to/ws"}, "bad-value:workspace"),
        ({"step": "free text step"}, "bad-value:step"),
        ({"sinceprevms": "12"}, "bad-value:sinceprevms"),
        ({"host": "bad host"}, "bad-value:source"),
        ({"time": "2026-12-04 23:00:00"}, "bad-value:time"),
        ({"id": "not-a-uuid"}, "bad-value:id"),
    ],
)
def test_an_out_of_shape_envelope_attribute_is_refused_naming_it(over, reason):
    with pytest.raises(events.EventError) as err:
        _build("step-entered", **over)
    assert err.value.reason == reason


def test_a_run_without_a_task_yet_and_a_first_event_without_a_gap_build_cleanly():
    ev = _build("run-opened", task=None, workspace="none", sinceprevms=None)
    assert "task" not in ev and ev["sinceprevms"] is None and ev["workspace"] == "none"


def test_reader_returns_only_the_known_version_and_reports_each_skipped_type(tmp_path):
    good = _build("run-opened", seq=1)
    v2 = {**_build("step-entered", seq=2), "type": "dev.trailhead.craft.run.step-entered.v2"}
    odd = {**_build("step-entered", seq=3), "type": "dev.trailhead.craft.run.mystery.v1"}
    again = _build("step-entered", seq=4)
    _write_events(tmp_path / "events" / "hostA" / "a.jsonl", good, v2, odd, again)

    got, skips = events.read_events(tmp_path)

    assert [e["seq"] for e in got] == [1, 4]
    assert skips == [
        ("events/hostA/a.jsonl", 2, "unknown-version"),
        ("events/hostA/a.jsonl", 3, "unknown-kind"),
    ]


def test_reader_reports_a_torn_last_line_and_keeps_the_complete_ones(tmp_path):
    f = tmp_path / "events" / "h" / "a.jsonl"
    _write_events(f, _build("run-opened", seq=1), tail='{"specversion":"1.0","id":"3f2b')

    got, skips = events.read_events(tmp_path)

    assert [e["seq"] for e in got] == [1]
    assert skips == [("events/h/a.jsonl", 2, "torn-line")]


def test_reader_skips_a_repaired_tear_and_returns_the_event_after_it(tmp_path):
    f = tmp_path / "events" / "h" / "a.jsonl"
    _write_events(f, _build("run-opened", seq=1), tail='{"specversion":"1.0","id":"3f2b\n')
    with f.open("a") as fh:
        fh.write(events.serialize(_build("step-entered", seq=2)) + "\n")

    got, skips = events.read_events(tmp_path)

    assert [e["seq"] for e in got] == [1, 2]
    assert skips == [("events/h/a.jsonl", 2, "malformed-line")]


def test_reader_accepts_a_complete_last_line_that_only_lacks_its_newline(tmp_path):
    f = tmp_path / "events" / "h" / "a.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text(events.serialize(_build("run-opened")))

    got, skips = events.read_events(tmp_path)

    assert len(got) == 1 and skips == []


def test_reader_reports_a_line_that_parses_but_breaks_the_format(tmp_path):
    f = tmp_path / "events" / "h" / "a.jsonl"
    bad = _build("run-opened")
    bad["data"]["extra"] = "x"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps(bad) + "\n" + "[1,2]\n")

    got, skips = events.read_events(tmp_path)

    assert got == []
    assert skips == [("events/h/a.jsonl", 1, "invalid-event"), ("events/h/a.jsonl", 2, "invalid-event")]


def test_run_filter_keeps_one_run_across_host_files_ordered_by_seq_attempt_then_time(tmp_path):
    t = lambda s: f"2026-12-04T23:00:{s:02d}Z"  # noqa: E731
    mine = "run-mine"
    _write_events(
        tmp_path / "events" / "hostB" / "b.jsonl",
        _build("step-entered", runid=mine, seq=2, attempt=2, time=t(5)),
        _build("step-entered", runid="run-other", seq=1, time=t(1)),
        _build("step-entered", runid=mine, seq=2, attempt=1, time=t(9)),
    )
    _write_events(
        tmp_path / "events" / "hostA" / "a.jsonl",
        _build("run-opened", runid=mine, seq=1, time=t(30)),
        _build("step-entered", runid=mine, seq=2, attempt=2, time=t(2)),
        _build("run-closed", runid="run-other", seq=9, time=t(3)),
    )

    got, skips = events.read_events(tmp_path, run=mine)

    assert skips == []
    assert [(e["seq"], e["attempt"], e["time"][-3:-1]) for e in got] == [
        (1, 1, "30"),
        (2, 1, "09"),
        (2, 2, "02"),
        (2, 2, "05"),
    ]
    everything, _ = events.read_events(tmp_path)
    assert len(everything) == 6


def test_a_vault_without_an_events_folder_reads_as_empty(tmp_path):
    assert events.read_events(tmp_path) == ([], [])


def _cli(tmp_path, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "read", "--vault", str(tmp_path), *args],
        capture_output=True,
        text=True,
    )


def test_cli_json_stdout_parses_and_skips_go_to_stderr_only(tmp_path):
    _write_events(
        tmp_path / "events" / "h" / "a.jsonl",
        _build("run-opened", seq=1),
        tail='{"torn":',
    )

    done = _cli(tmp_path, "--json")

    assert done.returncode == 0
    assert [e["seq"] for e in json.loads(done.stdout)] == [1]
    assert done.stderr.splitlines() == ["skipped: events/h/a.jsonl:2 torn-line"]


def test_cli_run_filter_limits_the_printed_events(tmp_path):
    _write_events(
        tmp_path / "events" / "h" / "a.jsonl",
        _build("run-opened", runid="run-a", seq=1),
        _build("run-opened", runid="run-b", seq=1),
    )

    done = _cli(tmp_path, "--run", "run-b", "--json")

    assert [e["runid"] for e in json.loads(done.stdout)] == ["run-b"]
    assert done.stderr == ""
