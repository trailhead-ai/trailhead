"""The builder vault-read counting script: per executor transcript, how many parent-plan task records,
repeat shows and area or ADR profiles the run showed through the lore CLI. Everything runs through the
script's own entry points on fixture transcripts under fixtures/builder_vault_reads/."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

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


def test_the_command_line_totals_the_runs_it_is_given():
    out = subprocess.run(
        [sys.executable, str(SCRIPT), str(FIXTURES / "none-plan-run.jsonl"), str(FIXTURES / "several.jsonl")],
        capture_output=True, text=True, check=True,
    ).stdout
    report = json.loads(out)
    assert [r["parent_plan_shows"] for r in report["runs"]] == [0, 2]
    assert report["totals"] == {"runs": 2, "parent_plan_shows": 2, "repeat_shows": 4, "area_adr_shows": 3}
