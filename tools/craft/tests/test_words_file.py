"""words_file's file handling: a words file is read from any path that names a regular file, and
removed only when it sits inside the temp directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"))

import words_file  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402


@pytest.fixture
def temp_dir(tmp_path, monkeypatch):
    directory = tmp_path / "temp"
    directory.mkdir()
    monkeypatch.setenv("TMPDIR", str(directory))
    return directory


@pytest.mark.parametrize("where", ["outside-temp", "nested-in-temp"])
def test_a_words_file_with_any_name_at_any_path_is_read(tmp_path, temp_dir, where):
    base = tmp_path / "notes" if where == "outside-temp" else temp_dir / "session-1000"
    base.mkdir()
    path = base / "answer.txt"
    path.write_text("banner showed 2", encoding="utf-8")

    assert words_file.read_text(str(path), "--words-file") == "banner showed 2"


def test_a_symlink_is_refused_and_its_target_is_not_read(tmp_path, temp_dir):
    target = tmp_path / "secret.txt"
    target.write_text("not for the spec", encoding="utf-8")
    link = temp_dir / "answer.txt"
    link.symlink_to(target)

    with pytest.raises(Refusal) as refusal:
        words_file.read_text(str(link), "--words-file")

    assert (refusal.value.reason_code, refusal.value.exit_code) == ("invalid-arguments", 2)
    assert "symlink" in str(refusal.value)


def test_a_file_inside_the_temp_directory_is_removed_whatever_its_name(temp_dir):
    nested = temp_dir / "session-1000"
    nested.mkdir()
    path = nested / "answer.txt"
    path.write_text("x", encoding="utf-8")

    words_file.remove(str(path))

    assert not path.exists()


def test_a_file_outside_the_temp_directory_is_read_but_left_in_place(tmp_path, temp_dir):
    path = tmp_path / "answer.txt"
    path.write_text("keep me", encoding="utf-8")

    words_file.remove(str(path))

    assert path.read_text(encoding="utf-8") == "keep me"
