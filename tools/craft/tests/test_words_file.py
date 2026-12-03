"""words_file's file checks: a words file is read, and removed, only when it is a plain file the
given user owns and `mktemp` could have made."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"))

import words_file  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402


@pytest.fixture
def words_path(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    path = tmp_path / "tmp.words0001"
    path.write_text("banner showed 2", encoding="utf-8")
    return path


def test_a_words_file_owned_by_the_caller_is_read_and_removed(words_path):
    uid = os.stat(words_path).st_uid

    assert words_file.read_text(str(words_path), "--words-file", uid=uid) == "banner showed 2"
    words_file.remove(str(words_path), uid=uid)

    assert not words_path.exists()


def test_a_words_file_owned_by_someone_else_is_refused_and_left_alone(words_path):
    other = os.stat(words_path).st_uid + 1

    with pytest.raises(Refusal) as refusal:
        words_file.read_text(str(words_path), "--words-file", uid=other)
    words_file.remove(str(words_path), uid=other)

    assert (refusal.value.reason_code, refusal.value.exit_code) == ("invalid-arguments", 2)
    assert words_path.read_text(encoding="utf-8") == "banner showed 2"
