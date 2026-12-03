"""The builder vault-read counting script: per executor transcript, how many parent-plan task records,
repeat shows and area or ADR profiles the run showed through the lore CLI. Everything runs through the
script's own entry points on fixture transcripts under fixtures/builder_vault_reads/."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "tools" / "craft" / "experiments" / "builder-vault-read-counts" / "count_reads.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "builder_vault_reads"

_spec = importlib.util.spec_from_file_location("count_reads_under_test", SCRIPT)
count_reads = importlib.util.module_from_spec(_spec)
sys.modules["count_reads_under_test"] = count_reads
_spec.loader.exec_module(count_reads)


def _counts(name):
    run = count_reads.count_run(FIXTURES / name)
    return run["parent_plan_shows"], run["repeat_shows"], run["area_adr_shows"]


def test_a_run_that_shows_only_its_own_task_once_counts_none_of_each():
    assert _counts("none-plan-run.jsonl") == (0, 0, 0)


def test_a_run_with_one_parent_plan_show_one_repeat_and_one_area_show_counts_one_of_each():
    assert _counts("one-of-each.jsonl") == (1, 1, 1)


def test_a_run_with_several_shows_counts_each_including_repeats_of_its_own_task():
    assert _counts("several.jsonl") == (2, 4, 3)


def test_a_standalone_run_counts_a_second_task_record_as_a_plan_read():
    assert _counts("standalone-run.jsonl") == (1, 0, 0)


def test_the_vault_flag_in_either_position_names_the_same_record():
    assert _counts("vault-flag-either-side.jsonl") == (0, 1, 0)


def test_lesson_text_fenced_in_the_dispatch_does_not_change_which_task_is_the_runs_own():
    assert _counts("lesson-fence-dispatch.jsonl") == (1, 0, 0)


@pytest.mark.parametrize("fixture", ["plan-dispatch-names-dependency.jsonl", "plan-dispatch-lists-dependencies.jsonl"])
def test_a_plan_run_reading_a_dependency_the_dispatch_names_counts_only_the_plan_as_a_parent_read(fixture):
    run = count_reads.count_run(FIXTURES / fixture)
    assert run["own_task"] == "task/addup-abs-option"
    assert run["parent_plan_shows"] == 1


def test_a_command_chained_after_a_show_with_a_semicolon_still_names_the_same_record():
    assert _counts("show-before-semicolon.jsonl") == (0, 1, 0)


def test_every_show_in_a_chained_or_piped_command_is_counted():
    assert _counts("two-shows-in-one-command.jsonl") == (0, 0, 1)


def test_the_vault_flag_before_the_record_subcommand_still_counts_the_show():
    assert _counts("vault-flag-before-subcommand.jsonl") == (0, 0, 1)


def test_malformed_lines_are_skipped_and_reported_without_aborting_the_other_files():
    bad = FIXTURES / "malformed-lines.jsonl"
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(bad), str(FIXTURES / "one-of-each.jsonl")],
        capture_output=True, text=True,
    )
    assert done.returncode == 0
    report = json.loads(done.stdout)
    assert [r["area_adr_shows"] for r in report["runs"]] == [1, 1]
    assert f"{bad}: skipped 3 lines" in done.stderr


def test_a_message_with_null_content_does_not_abort_the_batch():
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(FIXTURES / "null-content.jsonl"), str(FIXTURES / "one-of-each.jsonl")],
        capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stderr
    assert [r["area_adr_shows"] for r in json.loads(done.stdout)["runs"]] == [1, 1]


def test_a_transcript_with_invalid_utf8_is_counted_without_aborting_the_batch():
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(FIXTURES / "invalid-utf8.jsonl"), str(FIXTURES / "one-of-each.jsonl")],
        capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stderr
    assert [r["area_adr_shows"] for r in json.loads(done.stdout)["runs"]] == [1, 1]


@pytest.mark.parametrize("name", ["no-such-transcript.jsonl", "."])
def test_a_transcript_that_cannot_be_read_is_reported_on_stderr_and_skipped(name):
    missing = FIXTURES / name
    done = subprocess.run(
        [sys.executable, str(SCRIPT), str(missing), str(FIXTURES / "one-of-each.jsonl")],
        capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert [r["area_adr_shows"] for r in report["runs"]] == [1]
    assert report["totals"]["runs"] == 1
    assert f"{missing}: cannot read" in done.stderr


def test_the_command_line_totals_the_runs_it_is_given():
    out = subprocess.run(
        [sys.executable, str(SCRIPT), str(FIXTURES / "none-plan-run.jsonl"), str(FIXTURES / "several.jsonl")],
        capture_output=True, text=True, check=True,
    ).stdout
    report = json.loads(out)
    assert [r["parent_plan_shows"] for r in report["runs"]] == [0, 2]
    assert report["totals"] == {"runs": 2, "parent_plan_shows": 2, "repeat_shows": 4, "area_adr_shows": 3}
