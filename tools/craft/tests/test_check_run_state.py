"""Tests for a check run's state file: the atomic write and the read that says why it cannot be read."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_run_state as crs  # noqa: E402


def state(skipped=(), never=(), awaiting=()):
    return crs.RunState(frozenset(skipped), frozenset(never), frozenset(awaiting))


FULL = state(
    skipped={("AC1", "slice-a"), ("AC2", None)},
    never={("AC3", "slice-b")},
    awaiting={("AC4", None), ("AC5", "slice-c")},
)


def test_a_written_state_reads_back_the_same(tmp_path):
    crs.write_state(tmp_path, FULL)
    assert crs.read_state(tmp_path) == FULL


def test_an_absent_file_reads_as_an_empty_state(tmp_path):
    assert crs.read_state(tmp_path) == crs.EMPTY_STATE == state()


@pytest.mark.parametrize("content, reason", [
    ("{not json", "not-json"),
    ('["a"]', "wrong-shape"),
    ('{"skipped": [["AC1"]], "not_to_ask_again": [], "awaiting_description": []}', "wrong-shape"),
    ('{"skipped": [["AC1", 3]], "not_to_ask_again": [], "awaiting_description": []}', "wrong-shape"),
    ('{"skipped": []}', "wrong-shape"),
])
def test_a_file_that_is_not_the_state_reads_as_unreadable_with_its_reason(tmp_path, content, reason):
    (tmp_path / crs.STATE_FILE).write_text(content)
    got = crs.read_state(tmp_path)
    assert isinstance(got, crs.Unreadable)
    assert got.reason == reason


def test_a_directory_in_place_of_the_file_reads_as_not_a_file(tmp_path):
    (tmp_path / crs.STATE_FILE).mkdir()
    got = crs.read_state(tmp_path)
    assert isinstance(got, crs.Unreadable)
    assert got.reason == "not-a-file"


def test_a_symlink_in_place_of_the_file_reads_as_a_symlink_and_is_not_followed(tmp_path):
    real = tmp_path / "real.json"
    crs.write_state(tmp_path, FULL)
    os.replace(tmp_path / crs.STATE_FILE, real)
    (tmp_path / crs.STATE_FILE).symlink_to(real)
    got = crs.read_state(tmp_path)
    assert isinstance(got, crs.Unreadable)
    assert got.reason == "symlink"


def test_a_hook_sees_the_previous_complete_state_and_the_new_one_lands_after(tmp_path):
    crs.write_state(tmp_path, FULL)
    seen = []
    new = state(skipped={("AC9", None)})
    crs.write_state(tmp_path, new, before_rename=lambda: seen.append(crs.read_state(tmp_path)))
    assert seen == [FULL]
    assert crs.read_state(tmp_path) == new


def test_a_hook_on_the_first_write_sees_an_absent_file(tmp_path):
    seen = []
    crs.write_state(tmp_path, FULL, before_rename=lambda: seen.append(crs.read_state(tmp_path)))
    assert seen == [crs.EMPTY_STATE]


def test_a_hook_that_raises_leaves_the_old_file_and_no_temp_file(tmp_path):
    crs.write_state(tmp_path, FULL)
    before = (tmp_path / crs.STATE_FILE).read_bytes()

    def boom():
        raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError, match="interrupted"):
        crs.write_state(tmp_path, state(skipped={("AC9", None)}), before_rename=boom)
    assert (tmp_path / crs.STATE_FILE).read_bytes() == before
    assert os.listdir(tmp_path) == [crs.STATE_FILE]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores folder permissions")
def test_a_write_into_a_read_only_folder_raises_a_named_error_and_keeps_the_old_file(tmp_path):
    crs.write_state(tmp_path, FULL)
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(crs.StateWriteError):
            crs.write_state(tmp_path, state())
    finally:
        tmp_path.chmod(0o700)
    assert crs.read_state(tmp_path) == FULL


def test_a_stale_temp_file_does_not_change_a_read(tmp_path):
    crs.write_state(tmp_path, FULL)
    (tmp_path / ".check-run-state-stale.tmp").write_text("{half")
    assert crs.read_state(tmp_path) == FULL


def test_a_stale_temp_file_alone_is_not_taken_for_the_state(tmp_path):
    (tmp_path / ".check-run-state-stale.tmp").write_text(json.dumps({"skipped": [["AC1", None]]}))
    assert crs.read_state(tmp_path) == crs.EMPTY_STATE
