"""Tests for the craft event format and its reader.

The format is a CloudEvents 1.0 envelope with a closed `data` field list per
kind; the reader returns the events it can trust and reports every line it
could not, so a caller can fail closed.
"""

from __future__ import annotations

import fcntl
import json
import os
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
    "docket-entries-can-depend-on-other-entries-in-the-same-list-and-the-docket-keeps-them-below-what-they-wait-on"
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
        "detail": "proposal.json does not hold: an entry move must be an object with exactly transition, parent",
    },
    "run-closed": {"outcome": "completed"},
    "line-acknowledged": {"file": "events/hosta/2026-11.jsonl", "line": 2},
    "worker-started": {"role": "executor", "model": "sonnet", "wkind": "ordinary"},
    "worker-finished": {
        "workerid": "a1b2c3d4e5f6a7b8c",
        "usage": {"claude-sonnet-4-5": {"in": 12, "out": 340, "cache_write": 5, "cache_read": 9000}},
    },
    "report-outcome": {
        "outcome": "DONE",
        "reportpath": "steps/0001-build/worker/attempt-1/report.json",
        "reportsha": events.short_hash(b"a report"),
    },
    "decision": {"option": 1, "basis": "operator"},
    "operator-answer": {
        "akind": "choose",
        "outcome": "confirm",
        "answerpath": "answers/0002-confirm-1.txt",
        "answersha": events.short_hash(b"yes, go ahead"),
    },
    "preparation-step": {"outcome": "item", "item": "ac7"},
    "ask": {"messagepath": "steps/0002-confirm/ask.md", "messagesha": events.short_hash(b"the question")},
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
        ("attempt-verdict", "detail", 7),
        ("attempt-verdict", "detail", ""),
        ("attempt-verdict", "detail", "x" * (events.DETAIL_MAX + 1)),
        ("attempt-verdict", "detail", "red \x1b[31m text"),
        ("attempt-verdict", "detail", "two\nlines"),
        ("attempt-verdict", "reportpath", "/etc/passwd"),
        ("attempt-verdict", "reportpath", "../outside.md"),
        ("attempt-verdict", "reportpath", "reports/a b.md"),
        ("run-closed", "outcome", "done, mostly"),
        ("line-acknowledged", "file", "/etc/passwd"),
        ("line-acknowledged", "file", "events/../x.jsonl"),
        ("line-acknowledged", "line", 0.5),
        ("line-acknowledged", "line", "2"),
        ("step-entered", "stepsha", "0123456789abcdef0"),
        ("step-entered", "stepsha", "0123456789ABCDEF"),
        ("worker-started", "model", "gpt"),
        ("worker-started", "wkind", "background"),
        ("worker-started", "role", "the executor agent"),
        ("worker-finished", "workerid", "../escape"),
        ("worker-finished", "usage", {"claude-sonnet-4-5": {"in": "12"}}),
        ("worker-finished", "usage", {"claude-sonnet-4-5": {"words": 12}}),
        ("worker-finished", "usage", {"unreadable": "the transcript was missing"}),
        ("worker-finished", "usage", 12),
        ("report-outcome", "outcome", "all done, mostly"),
        ("decision", "basis", "the operator shrugged"),
        ("decision", "option", -1),
        ("operator-answer", "akind", "shout"),
        ("operator-answer", "answerpath", "/home/me/answer.txt"),
        ("operator-answer", "answersha", "yes, go ahead"),
        ("preparation-step", "item", "an item with spaces"),
        ("ask", "messagepath", "../ask.md"),
        ("ask", "questionspath", "../questions.json"),
        ("ask", "questionssha", "0123456789abcdef0"),
        ("preparation-step", "reason", "Too many questions, sadly"),
    ],
)
def test_a_free_text_or_out_of_shape_value_is_refused_naming_the_field(kind, field, value):
    data = {**DATA_BY_KIND[kind], field: value}
    with pytest.raises(events.EventError) as err:
        _build(kind, data)
    assert err.value.reason == f"bad-value:{field}"


@pytest.mark.parametrize(
    "akind",
    [
        "confirm",
        "redirect",
        "stop",
        "choose",
        "free",
        "approve",
        "answer",
        "override",
        "change",
        "disposition",
        "reply",
        "council",
    ],
)
def test_each_answer_kind_the_engine_accepts_is_accepted_by_the_writer(akind):
    event = _build("operator-answer", {**DATA_BY_KIND["operator-answer"], "akind": akind})
    assert event["data"]["akind"] == akind


@pytest.mark.parametrize("verdict", ["valid", "failed", "interrupted"])
def test_each_verdict_the_run_directory_names_is_accepted(verdict):
    event = _build("attempt-verdict", {**DATA_BY_KIND["attempt-verdict"], "verdict": verdict})
    assert event["data"]["verdict"] == verdict


def test_a_step_entered_event_carries_the_hash_of_its_step_file():
    event = _build("step-entered", {"stepsha": events.short_hash(b"step")})
    assert event["data"] == {"stepsha": events.short_hash(b"step")}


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
        ({"time": "2026-13-45T25:61:61Z"}, "bad-value:time"),
        ({"id": "not-a-uuid"}, "bad-value:id"),
    ],
)
def test_an_out_of_shape_envelope_attribute_is_refused_naming_it(over, reason):
    with pytest.raises(events.EventError) as err:
        _build("step-entered", **over)
    assert err.value.reason == reason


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


def test_reader_reports_a_line_nested_too_deeply_to_parse_and_keeps_the_events_after_it(tmp_path):
    f = tmp_path / "events" / "h" / "a.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text("[" * 1_000_000 + "]" * 1_000_000 + "\n" + events.serialize(_build("run-opened")) + "\n")

    got, skips = events.read_events(tmp_path)

    assert [e["type"] for e in got] == [_build("run-opened")["type"]]
    assert skips == [("events/h/a.jsonl", 1, "malformed-line")]


@pytest.mark.parametrize("stamp", ["2026-13-45T25:61:61Z", "2026-02-30T00:00:00Z"])
def test_reader_skips_an_event_whose_time_is_shaped_right_but_is_not_a_moment(tmp_path, stamp):
    bad = {**_build("step-entered", seq=2), "time": stamp}
    f = tmp_path / "events" / "h" / "a.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text(
        "".join(json.dumps(e) + "\n" for e in (_build("run-opened", seq=1), bad, _build("step-entered", seq=3)))
    )

    got, skips = events.read_events(tmp_path)

    assert [e["seq"] for e in got] == [1, 3]
    assert skips == [("events/h/a.jsonl", 2, "invalid-event")]


def _fifo(path):
    os.mkfifo(path)


def _symlink_to_file(path):
    path.symlink_to(path.parent / "a.jsonl")


def _symlink_host_dir(path):
    path.symlink_to(path.parent / "h")


def test_reader_reads_nothing_through_a_symlinked_events_folder_and_reports_it(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    _write_events(elsewhere / "h" / "a.jsonl", _build("run-opened", seq=1))
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "events").symlink_to(elsewhere)

    got, skips = events.read_events(vault)

    assert got == []
    assert skips == [("events", 0, "unreadable-file")]


@pytest.mark.parametrize(
    "bad, make",
    [
        ("events/h/pipe.jsonl", _fifo),
        ("events/h/link.jsonl", _symlink_to_file),
        ("events/linked/a.jsonl", lambda p: _symlink_host_dir(p.parent)),
    ],
    ids=["fifo", "symlinked-file", "symlinked-host-directory"],
)
def test_reader_skips_a_month_file_that_is_not_a_plain_file_in_a_plain_directory(tmp_path, bad, make):
    _write_events(tmp_path / "events" / "h" / "a.jsonl", _build("run-opened", seq=1))
    make(tmp_path / bad)

    got, skips = events.read_events(tmp_path)

    assert [e["seq"] for e in got] == [1]
    assert skips == [(bad, 0, "unreadable-file")]


@pytest.mark.parametrize(
    "slack, seqs, skips_expected",
    [(0, [1], []), (-1, [], [("events/h/a.jsonl", 0, "unreadable-file")])],
    ids=["at-the-cap", "one-byte-over"],
)
def test_reader_skips_a_month_file_larger_than_the_size_cap(tmp_path, monkeypatch, slack, seqs, skips_expected):
    f = tmp_path / "events" / "h" / "a.jsonl"
    _write_events(f, _build("run-opened", seq=1))
    monkeypatch.setattr(events, "MAX_EVENT_FILE_BYTES", f.stat().st_size + slack)

    got, skips = events.read_events(tmp_path)

    assert [e["seq"] for e in got] == seqs
    assert skips == skips_expected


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


@pytest.mark.parametrize(
    "value, expected",
    [
        ("a" * 100, "a" * 100),
        ("a" * 101, "a" * 97 + "..."),
        ("tab\there\x7f\x1b[0m\x85end", "tab?here??[0m?end"),
        ("plain name-1.jsonl", "plain name-1.jsonl"),
    ],
    ids=["at-the-cap", "one-over-the-cap", "control-characters", "ordinary-text"],
)
def test_printable_caps_length_and_replaces_characters_that_are_not_printable(value, expected):
    assert events.printable(value) == expected


def test_cli_skip_lines_show_a_vault_chosen_path_without_control_characters_and_capped(tmp_path):
    host = tmp_path / "events" / ("evil\x1b[2J\nskipped: forged:1 x" + "n" * 180)
    host.mkdir(parents=True)
    (host / "a.jsonl").symlink_to(tmp_path / "missing")

    done = _cli(tmp_path)

    (line,) = done.stderr.splitlines()
    assert line.startswith("skipped: events/evil")
    assert line.endswith(" unreadable-file")
    assert "\x1b" not in done.stderr
    assert len(line) < 200


def test_cli_run_filter_limits_the_printed_events(tmp_path):
    _write_events(
        tmp_path / "events" / "h" / "a.jsonl",
        _build("run-opened", runid="run-a", seq=1),
        _build("run-opened", runid="run-b", seq=1),
    )

    done = _cli(tmp_path, "--run", "run-b", "--json")

    assert [e["runid"] for e in json.loads(done.stdout)] == ["run-b"]
    assert done.stderr == ""


# --- writer -----------------------------------------------------------------

from datetime import datetime, timedelta, timezone  # noqa: E402

import _lore_runner  # noqa: E402

lore_runner = _lore_runner.lore_runner  # the fixture, bound under its own name so pytest finds it

RUN = "20261104T120000Z-a1b2c3"
T0 = datetime(2026, 11, 4, 12, 0, 0, tzinfo=timezone.utc)
VAULT_LS = ["vault", "ls", "--json"]


def _fields(**over):
    fields = dict(
        runid=RUN,
        workspace="trailhead/engine",
        session="3f2b8c1e-5a47-4d0e-9b6a-2c1d7e8f9a0b",
        ritual="slice",
        step="build",
        seq=1,
        branch="main",
        attempt=1,
        spec="the-spec",
    )
    fields.update(over)
    return fields


def _clock(at):
    return lambda: at


def _append(runner, kind="step-entered", data=None, *, host="hosta", at=T0, **over):
    return events.append_event(
        kind,
        {} if data is None else data,
        runner=runner,
        host=host,
        now=_clock(at),
        **_fields(**over),
    )


def _vault(runner):
    return runner.vault_path("default")


def _lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_an_appended_event_lands_in_the_hosts_month_file_with_every_field(lore_runner):
    event = _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    path = _vault(lore_runner) / "events" / "hosta" / "2026-11.jsonl"
    (written,) = _lines(path)
    assert written == event
    events.validate_event(written)
    assert written["source"] == "craft/hosta"
    assert written["time"] == "2026-11-04T12:00:00.000Z"
    assert written["sinceprevms"] is None
    assert {"runid", "workspace", "session", "ritual", "step", "seq", "branch", "attempt", "spec"} <= written.keys()
    assert "task" not in written


def test_a_second_event_carries_the_clock_difference_since_the_runs_latest_event(lore_runner):
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})
    second = _append(lore_runner, seq=2, at=T0 + timedelta(seconds=2, milliseconds=500))

    assert second["sinceprevms"] == 2500
    first, again = _lines(_vault(lore_runner) / "events" / "hosta" / "2026-11.jsonl")
    assert first["sinceprevms"] is None and again["sinceprevms"] == 2500


def test_since_previous_counts_from_the_latest_event_of_any_host_and_ignores_other_runs(lore_runner):
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"}, host="hosta")
    _append(lore_runner, seq=2, host="hostb", at=T0 + timedelta(seconds=10))
    _append(lore_runner, runid="20261104T110000Z-ffffff", host="hostb", at=T0 + timedelta(seconds=11))

    third = _append(lore_runner, seq=3, host="hosta", at=T0 + timedelta(seconds=14))

    assert third["sinceprevms"] == 4000


def test_a_clock_behind_the_latest_event_reports_zero_milliseconds(lore_runner):
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"}, at=T0 + timedelta(seconds=5))

    assert _append(lore_runner, seq=2, at=T0)["sinceprevms"] == 0


def test_an_event_in_a_new_month_goes_to_a_new_file_and_still_counts_from_the_run_start(lore_runner):
    _append(
        lore_runner,
        "run-opened",
        {"repokey": "0123456789abcdef"},
        at=datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc),
    )

    second = _append(lore_runner, seq=2, at=datetime(2026, 12, 1, 0, 0, 1, tzinfo=timezone.utc))

    hostdir = _vault(lore_runner) / "events" / "hosta"
    assert sorted(p.name for p in hostdir.iterdir()) == ["2026-11.jsonl", "2026-12.jsonl"]
    assert [e["seq"] for e in _lines(hostdir / "2026-12.jsonl")] == [2]
    assert second["sinceprevms"] == 2000


def test_two_hosts_write_two_files_and_neither_writes_the_others(lore_runner):
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"}, host="hosta")
    _append(lore_runner, seq=2, host="hostb", at=T0 + timedelta(seconds=1))
    _append(lore_runner, seq=3, host="hosta", at=T0 + timedelta(seconds=2))

    root = _vault(lore_runner) / "events"
    assert [e["seq"] for e in _lines(root / "hosta" / "2026-11.jsonl")] == [1, 3]
    assert [e["seq"] for e in _lines(root / "hostb" / "2026-11.jsonl")] == [2]
    assert {e["source"] for e in _lines(root / "hostb" / "2026-11.jsonl")} == {"craft/hostb"}


def test_appends_only_add_bytes_and_a_torn_tail_gets_one_repair_newline(lore_runner):
    path = _vault(lore_runner) / "events" / "hosta" / "2026-11.jsonl"
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})
    before = path.read_bytes()
    _append(lore_runner, seq=2, at=T0 + timedelta(seconds=1))
    after = path.read_bytes()
    assert after.startswith(before)
    clean_added = after[len(before) :]
    assert clean_added.endswith(b"\n") and clean_added.count(b"\n") == 1

    with path.open("ab") as handle:
        handle.write(b'{"torn":')
    torn = path.read_bytes()
    _append(lore_runner, seq=3, at=T0 + timedelta(seconds=2))
    repaired = path.read_bytes()

    assert repaired.startswith(torn)
    added = repaired[len(torn) :]
    assert added.startswith(b'\n{"') and added.endswith(b"\n") and added.count(b"\n") == 2
    assert [e["seq"] for e in events.read_events(_vault(lore_runner))[0]] == [1, 2, 3]


@pytest.mark.parametrize(
    "kind,data,over,field",
    [
        ("step-entered", {}, {"task": "a" * 40 + "0123456789"}, "task"),
        ("step-entered", {}, {"task": "ghp_" + "A1b2C3d4" * 4 + "wxyz"}, "task"),
        ("attempt-verdict", {"verdict": "failed", "reason": "0123456789abcdef" * 3}, {}, "reason"),
    ],
)
def test_a_credential_shaped_value_is_refused_naming_the_field_and_the_file_is_unchanged(
    lore_runner, kind, data, over, field
):
    path = _vault(lore_runner) / "events" / "hosta" / "2026-11.jsonl"
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})
    before = path.read_bytes()

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, kind, data, seq=2, at=T0 + timedelta(seconds=1), **over)

    assert err.value.code == "credential-shaped"
    assert err.value.reason == f"credential-shaped:{field}"
    secret = over.get("task") or data["reason"]
    assert secret not in str(err.value)
    assert path.read_bytes() == before


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_an_unwritable_host_directory_is_refused_and_nothing_is_created(lore_runner):
    hostdir = _vault(lore_runner) / "events" / "hosta"
    hostdir.mkdir(parents=True)
    hostdir.chmod(0o500)
    try:
        with pytest.raises(events.EventRefused) as err:
            _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})
        assert err.value.code == "unwritable"
        assert list(hostdir.iterdir()) == []
    finally:
        hostdir.chmod(0o700)


def test_a_symlinked_host_directory_is_refused_and_its_target_is_untouched(lore_runner, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (_vault(lore_runner) / "events").mkdir()
    (_vault(lore_runner) / "events" / "hosta").symlink_to(elsewhere)

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    assert err.value.code == "unwritable"
    assert list(elsewhere.iterdir()) == []


def test_a_symlinked_events_folder_is_refused_and_nothing_is_created_behind_it(lore_runner, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (_vault(lore_runner) / "events").symlink_to(elsewhere)

    with pytest.raises(events.EventRefused):
        _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    assert list(elsewhere.iterdir()) == []


def test_the_writer_checks_for_symlinks_before_creating_any_directory(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "events").symlink_to(elsewhere)

    with pytest.raises(events.EventRefused) as err:
        events._write_locked(vault / "events" / "hosta" / "2026-11.jsonl", b"{}\n")

    assert err.value.code == "unwritable"
    assert list(elsewhere.iterdir()) == []


def test_a_symlinked_month_file_is_refused_and_its_target_is_untouched(lore_runner, tmp_path):
    target = tmp_path / "target.jsonl"
    target.write_text("keep\n")
    hostdir = _vault(lore_runner) / "events" / "hosta"
    hostdir.mkdir(parents=True)
    (hostdir / "2026-11.jsonl").symlink_to(target)

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    assert err.value.code == "read-failed"
    assert target.read_text() == "keep\n"


def test_a_write_cut_short_by_a_file_size_limit_leaves_the_file_as_it_was(lore_runner):
    import resource
    import signal

    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})
    path = _vault(lore_runner) / "events" / "hosta" / "2026-11.jsonl"
    before = path.read_bytes()
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    # Linux caps the file offset a write reaches, macOS the bytes of one write (and a truncate back to the
    # old size must stay under the cap). A line longer than the file plus the 100 bytes of headroom is cut
    # short on both.
    resource.setrlimit(resource.RLIMIT_FSIZE, (len(before) + 100, hard))
    long_verdict = {"verdict": "failed", "reason": "write-failed", "detail": ("a few words " * 40)[: events.DETAIL_MAX]}
    try:
        with pytest.raises(events.EventRefused) as err:
            _append(lore_runner, "attempt-verdict", long_verdict, seq=2, at=T0 + timedelta(seconds=1))
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        signal.signal(signal.SIGXFSZ, previous)

    assert err.value.code == "write-failed"
    assert path.read_bytes() == before


def test_a_shared_default_vault_is_refused_and_nothing_is_written(lore_runner, tmp_path):
    vault = _vault(lore_runner)
    lore_runner.inject(
        VAULT_LS,
        returncode=0,
        stdout=json.dumps([{"name": "default", "scope": "default", "shared": True, "path": str(vault), "records": 0}]),
    )

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    assert err.value.code == "vault-shared"
    assert not (vault / "events").exists()


def test_a_month_before_the_month_preceding_the_runs_opening_is_never_read(lore_runner):
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})
    earlier = _vault(lore_runner) / "events" / "hosta" / "2026-09.jsonl"
    earlier.mkdir()

    second = _append(lore_runner, seq=2, at=T0 + timedelta(seconds=1))

    assert second["sinceprevms"] == 1000


@pytest.mark.parametrize(
    "runid, floor",
    [
        ("20261104T120000Z-a1b2c3", "2026-10"),
        ("20260101T000000Z-a1b2c3", "2025-12"),
        ("20260301T000000Z-a1b2c3", "2026-02"),
    ],
)
def test_reads_for_a_run_start_at_the_month_before_its_opening(runid, floor):
    assert events.read_floor_month(runid) == floor


def test_the_month_preceding_the_runs_opening_is_read_for_a_host_with_a_slow_clock(lore_runner):
    (_vault(lore_runner) / "events" / "hostb" / "2026-10.jsonl").mkdir(parents=True)

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, seq=2)

    assert err.value.code == "read-failed"


def test_an_unreadable_month_from_the_opening_month_on_is_refused(lore_runner):
    (_vault(lore_runner) / "events" / "hosta" / "2026-11.jsonl").mkdir(parents=True)

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, seq=2)

    assert err.value.code == "read-failed"


@pytest.mark.parametrize(
    "injection,code",
    [
        ({"returncode": 1, "stderr": "boom"}, "lore-failed"),
        ({"raises": FileNotFoundError("lore")}, "lore-unavailable"),
        ({"raises": subprocess.TimeoutExpired("lore", 1)}, "lore-unavailable"),
        ({"returncode": 0, "stdout": "not json"}, "lore-bad-output"),
        ({"returncode": 0, "stdout": "[]"}, "no-default-vault"),
        ({"raises": UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")}, "lore-bad-output"),
        ({"raises": PermissionError("lore")}, "lore-unavailable"),
    ],
)
def test_a_lore_failure_is_refused_with_its_own_reason_code(lore_runner, injection, code):
    lore_runner.inject(VAULT_LS, **injection)

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    assert err.value.code == code
    assert not (_vault(lore_runner) / "events").exists()


@pytest.mark.parametrize(
    "listing, code",
    [
        ({"scope": "default", "path": "VAULT"}, "vault-shared-unknown"),
        ({"scope": "default", "shared": "false", "path": "VAULT"}, "vault-shared-unknown"),
        ({"scope": "default", "shared": None, "path": "VAULT"}, "vault-shared-unknown"),
        ({"scope": "default", "shared": True, "path": "VAULT"}, "vault-shared"),
        ({"scope": "default", "shared": False, "path": "relative/vault"}, "vault-missing"),
    ],
    ids=["no-shared-key", "shared-as-string", "shared-null", "shared-true", "relative-path"],
)
def test_a_vault_listing_that_does_not_prove_it_is_private_and_absolute_is_refused(
    lore_runner, tmp_path, monkeypatch, listing, code
):
    vault = _vault(lore_runner)
    relative = tmp_path / "relative" / "vault"
    relative.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    entry = {k: (str(vault) if v == "VAULT" else v) for k, v in listing.items()}
    lore_runner.inject(VAULT_LS, returncode=0, stdout=json.dumps([entry]))

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    assert err.value.code == code
    assert not (vault / "events").exists()


def test_a_vault_path_that_is_not_a_directory_is_refused(lore_runner, tmp_path):
    lore_runner.inject(
        VAULT_LS,
        returncode=0,
        stdout=json.dumps([{"name": "default", "scope": "default", "shared": False, "path": str(tmp_path / "gone")}]),
    )

    with pytest.raises(events.EventRefused) as err:
        _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    assert err.value.code == "vault-missing"


def test_an_injected_vault_root_that_does_not_exist_is_refused_and_not_created(tmp_path):
    gone = tmp_path / "gone"

    with pytest.raises(events.EventRefused) as err:
        events.append_event(
            "run-opened", {"repokey": "0123456789abcdef"}, host="hosta", now=_clock(T0), vault_root=gone, **_fields()
        )

    assert err.value.code == "vault-missing"
    assert not gone.exists()


def test_an_injected_vault_root_skips_lore_entirely(tmp_path):
    def no_lore(argv, stdin=None):
        raise AssertionError("lore was called")

    events.append_event(
        "step-entered", {}, runner=no_lore, vault_root=tmp_path, host="hosta", now=_clock(T0), **_fields()
    )

    assert (tmp_path / "events" / "hosta" / "2026-11.jsonl").is_file()


@pytest.mark.parametrize("bad", ["Host", "-h", "a/b", "", "a b"])
def test_an_injected_host_that_is_not_a_valid_name_is_refused(tmp_path, bad):
    with pytest.raises(events.EventRefused) as err:
        events.append_event("step-entered", {}, vault_root=tmp_path, host=bad, now=_clock(T0), **_fields())

    assert err.value.code == "bad-host"
    assert not (tmp_path / "events").exists()


def test_a_runid_without_its_opening_timestamp_is_refused(tmp_path):
    with pytest.raises(events.EventRefused) as err:
        events.append_event(
            "step-entered", {}, vault_root=tmp_path, host="hosta", now=_clock(T0), **_fields(runid="run-1")
        )

    assert err.value.code == "bad-runid"


def test_an_event_that_breaks_the_format_is_refused_and_writes_nothing(tmp_path):
    with pytest.raises(events.EventRefused) as err:
        events.append_event(
            "step-entered", {"extra": 1}, vault_root=tmp_path, host="hosta", now=_clock(T0), **_fields()
        )

    assert err.value.code == "invalid-event"
    assert err.value.reason == "invalid-event:unknown-field:extra"
    assert not (tmp_path / "events").exists()


_CONCURRENT_WRITER = """
import sys
from datetime import datetime, timezone
sys.path.insert(0, sys.argv[1])
import events
vault, label = sys.argv[2], sys.argv[3]
now = lambda: datetime(2026, 11, 4, 12, 0, 0, tzinfo=timezone.utc)
for i in range(int(sys.argv[4])):
    events.append_event(
        "step-entered", {}, vault_root=vault, host="hosta", now=now,
        runid="20261104T120000Z-a1b2c3", workspace="none", session="s1", ritual="slice",
        step="build", seq=i + 1, branch=label, attempt=1, spec="the-spec",
    )
"""


def test_two_processes_appending_to_one_file_leave_every_line_whole(tmp_path):
    procs = [
        subprocess.Popen([sys.executable, "-c", _CONCURRENT_WRITER, str(SCRIPTS), str(tmp_path), label, "200"])
        for label in ("left", "right")
    ]
    assert [p.wait(timeout=300) for p in procs] == [0, 0]

    path = tmp_path / "events" / "hosta" / "2026-11.jsonl"
    parsed = _lines(path)
    assert len(parsed) == 400
    found, skips = events.read_events(tmp_path)
    assert skips == [] and len(found) == 400


def test_an_append_waits_while_another_process_holds_the_files_lock(tmp_path):
    path = tmp_path / "events" / "hosta" / "2026-11.jsonl"
    path.parent.mkdir(parents=True)
    holder = os.open(path, os.O_RDWR | os.O_CREAT)
    fcntl.flock(holder, fcntl.LOCK_EX)
    writer = subprocess.Popen([sys.executable, "-c", _CONCURRENT_WRITER, str(SCRIPTS), str(tmp_path), "left", "1"])
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            writer.wait(timeout=1.5)
        assert path.read_bytes() == b""
    finally:
        os.close(holder)
    assert writer.wait(timeout=60) == 0
    assert len(_lines(path)) == 1


def test_an_append_waits_while_the_vaults_write_lock_is_held(tmp_path):
    lock = os.open(tmp_path / ".lore.lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(lock, fcntl.LOCK_EX)
    writer = subprocess.Popen([sys.executable, "-c", _CONCURRENT_WRITER, str(SCRIPTS), str(tmp_path), "left", "1"])
    path = tmp_path / "events" / "hosta" / "2026-11.jsonl"
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            writer.wait(timeout=1.5)
        assert not path.exists() or path.read_bytes() == b""
    finally:
        os.close(lock)
    assert writer.wait(timeout=60) == 0
    assert len(_lines(path)) == 1


def _hosts_env(tmp_path, content=None, **extra):
    cfg = tmp_path / "camp-cfg"
    cfg.mkdir(exist_ok=True)
    if content is not None:
        (cfg / "hosts.toml").write_bytes(content if isinstance(content, bytes) else content.encode())
    return {"HOME": str(tmp_path / "home"), "CAMP_CONFIG_DIR": str(cfg), **extra}


def test_the_declared_camp_host_names_the_event_file_when_no_host_is_injected(lore_runner, tmp_path):
    env = _hosts_env(tmp_path, 'self_name = "andromeda"\n')

    event = events.append_event("step-entered", {}, runner=lore_runner, env=env, now=_clock(T0), **_fields())

    assert event["source"] == "craft/andromeda"
    assert (_vault(lore_runner) / "events" / "andromeda" / "2026-11.jsonl").is_file()


@pytest.mark.parametrize(
    "hostname,expected",
    [("Tom-Laptop.local", "tom-laptop"), ("My_Host", "myhost"), ("ANDROMEDA", "andromeda"), ("-a_b-", "ab-")],
)
def test_an_undeclared_host_falls_back_to_the_short_hostname_reduced_to_name_characters(tmp_path, hostname, expected):
    env = _hosts_env(tmp_path)

    assert events.declared_host_name(env) is None
    assert events.host_name(env, hostname=lambda: hostname) == expected


def test_a_hostname_with_nothing_usable_is_refused(tmp_path):
    with pytest.raises(events.EventRefused) as err:
        events.host_name(_hosts_env(tmp_path), hostname=lambda: "___")

    assert err.value.code == "bad-host"


def test_a_malformed_declared_name_is_refused_not_replaced_by_the_hostname(tmp_path):
    env = _hosts_env(tmp_path, 'self_name = "Not Valid"\n')

    with pytest.raises(events.EventRefused) as err:
        events.host_name(env, hostname=lambda: "fallback")

    assert err.value.code == "host-identity-malformed"


_CAMP_PLUGIN_DIR = Path(__file__).resolve().parents[2] / "camp" / "plugins" / "camp"

_GOLDEN = [
    ("valid", 'self_name = "andromeda"\n', {}),
    ("no-file", None, {}),
    ("no-key", 'other = "x"\n', {}),
    ("non-string", "self_name = 5\n", {}),
    ("empty", 'self_name = ""\n', {}),
    ("uppercase", 'self_name = "Andromeda"\n', {}),
    ("leading-hyphen", 'self_name = "-x"\n', {}),
    ("underscore", 'self_name = "a_b"\n', {}),
    ("trailing-newline", 'self_name = "andromeda\\n"\n', {}),
    ("malformed-toml", "self_name = \n", {}),
    ("bad-utf8", b'self_name = "\xff\xfe"\n', {}),
    ("camp-config-dir", 'self_name = "viaconfigdir"\n', {"layout": "camp_dir"}),
    ("camp-config-dir-relative", 'self_name = "rel"\n', {"layout": "relative"}),
    ("xdg-config-home", 'self_name = "viaxdg"\n', {"layout": "xdg"}),
    ("home-only", 'self_name = "viahome"\n', {}),
    ("empty-camp-config-dir-falls-through", 'self_name = "fall"\n', {"env_extra": {"CAMP_CONFIG_DIR": ""}}),
]


def _golden_env(tmp_path, case_id, content, layout="home", env_extra=None):
    root = tmp_path / case_id
    home = root / "home"
    home.mkdir(parents=True)
    env = {"HOME": str(home)}
    if layout == "home":
        cfg = home / ".config" / "camp"
    elif layout == "xdg":
        cfg = root / "xdg" / "camp"
        env["XDG_CONFIG_HOME"] = str(root / "xdg")
    elif layout == "camp_dir":
        cfg = root / "camp-cfg"
        env["CAMP_CONFIG_DIR"] = str(cfg)
        env["XDG_CONFIG_HOME"] = str(root / "ignored-xdg")
    else:
        cfg = root / "relative-cfg"
        env["CAMP_CONFIG_DIR"] = "relative-cfg"
    if content is not None:
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "hosts.toml").write_bytes(content if isinstance(content, bytes) else content.encode())
    env.update(env_extra or {})
    return env


@pytest.mark.parametrize("case_id,content,opts", _GOLDEN, ids=[c[0] for c in _GOLDEN])
def test_declared_host_name_agrees_with_camps_own_reader(tmp_path, case_id, content, opts):
    sys.path.insert(0, str(_CAMP_PLUGIN_DIR))
    try:
        from camp.host.config import self_host_name
    finally:
        sys.path.remove(str(_CAMP_PLUGIN_DIR))
    env = _golden_env(tmp_path, case_id, content, **opts)

    try:
        expected = ("ok", self_host_name(env=dict(env)))
    except Exception:
        expected = ("raises", None)
    try:
        actual = ("ok", events.declared_host_name(dict(env)))
    except events.EventRefused:
        actual = ("raises", None)

    assert actual == expected


def _cli_append(tmp_path, *args, env=None):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "append",
            "--vault",
            str(tmp_path),
            "--host",
            "hosta",
            "--runid",
            RUN,
            "--workspace",
            "none",
            "--session",
            "s1",
            "--ritual",
            "slice",
            "--step",
            "build",
            "--seq",
            "1",
            "--branch",
            "main",
            "--attempt",
            "1",
            "--spec",
            "the-spec",
            *args,
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def test_cli_append_writes_the_event_and_prints_it(tmp_path):
    done = _cli_append(tmp_path, "--kind", "run-opened", "--data", '{"repokey": "0123456789abcdef"}')

    assert done.returncode == 0, done.stderr
    printed = json.loads(done.stdout)
    files = list((tmp_path / "events" / "hosta").glob("*.jsonl"))
    assert [_lines(f) for f in files] == [[printed]]


def test_cli_append_refusal_exits_two_with_the_reason_and_never_the_value(tmp_path):
    secret = "a" * 40 + "0123456789"

    done = _cli_append(tmp_path, "--kind", "step-entered", "--task", secret)

    assert done.returncode == 2
    assert done.stderr.strip() == "refused: credential-shaped:task"
    assert secret not in done.stdout + done.stderr
    assert not (tmp_path / "events").exists()


def test_cli_read_without_vault_reads_the_default_vault_through_lore(lore_runner, capsys):
    _append(lore_runner, "run-opened", {"repokey": "0123456789abcdef"})

    code = events.main(["read", "--json"], runner=lore_runner)

    assert code == 0
    assert [e["seq"] for e in json.loads(capsys.readouterr().out)] == [1]


def test_cli_read_without_vault_refuses_when_lore_cannot_name_one(lore_runner, capsys):
    lore_runner.inject(VAULT_LS, returncode=1)

    code = events.main(["read", "--json"], runner=lore_runner)

    assert code == 2
    assert capsys.readouterr().err.strip() == "refused: lore-failed"


NEW_KINDS = [
    "worker-started",
    "worker-finished",
    "report-outcome",
    "decision",
    "operator-answer",
    "preparation-step",
    "ask",
]


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_a_run_engine_event_round_trips_through_the_reader(tmp_path, kind):
    ev = _build(kind)
    _write_events(tmp_path / "events" / "h" / "a.jsonl", ev)

    got, skips = events.read_events(tmp_path)

    assert skips == []
    assert got == [ev]


@pytest.mark.parametrize("kind", NEW_KINDS + ["step-entered", "attempt-verdict"])
def test_any_event_carries_the_operator_sessions_id_total_and_usage_since_the_previous_event(tmp_path, kind):
    session = {
        "opsession": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
        "optotal": {"claude-opus-4-5": {"in": 100, "out": 50}},
        "opusage": {"claude-opus-4-5": {"in": 100, "out": 50}},
    }
    ev = _build(kind, {**DATA_BY_KIND[kind], **session})
    _write_events(tmp_path / "events" / "h" / "a.jsonl", ev)

    got, skips = events.read_events(tmp_path)

    assert skips == []
    assert {k: got[0]["data"].get(k) for k in session} == session


def test_an_unreadable_session_total_is_recorded_as_unreadable_with_a_reason_and_no_number():
    ev = _build("ask", {**DATA_BY_KIND["ask"], "optotal": {"unreadable": "session-transcript-missing"}})
    assert ev["data"]["optotal"] == {"unreadable": "session-transcript-missing"}


@pytest.mark.parametrize(
    "total", [{"unreadable": "x", "claude-opus-4-5": {"in": 1}}, {"claude-opus-4-5": {"in": -1}}, {"a b": {"in": 1}}]
)
def test_a_session_total_that_mixes_unreadable_with_numbers_or_breaks_the_shape_is_refused(total):
    with pytest.raises(events.EventError) as err:
        _build("ask", {**DATA_BY_KIND["ask"], "optotal": total})
    assert err.value.reason == "bad-value:optotal"
