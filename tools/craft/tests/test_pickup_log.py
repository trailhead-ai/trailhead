"""pickup_log.py — the log format's reading half. Driven through the public functions over real
files under tmp_path: the root walk over real directory trees, read_log over real log files."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import pickup_log  # noqa: E402


def _manifest(root: Path, member_paths=None, **override):
    root.mkdir(parents=True, exist_ok=True)
    paths = [root / "trailhead"] if member_paths is None else member_paths
    body = {
        "group": "g",
        "slug": "s",
        "members": [{"name": p.name, "worktree_path": str(p)} for p in paths],
    }
    body.update(override)
    (root / "manifest.json").write_text(json.dumps(body))


def _line(**fields):
    entry = {"format": 1, "ritual": "slice", "milestone": "start"}
    entry.update(fields)
    return json.dumps(entry)


def _log(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "craft-pickup.jsonl"
    path.write_text(text)
    return path


def test_root_is_found_from_the_root_itself_and_from_a_member_two_levels_down(tmp_path):
    root = tmp_path / "ws"
    _manifest(root)
    deep = root / "trailhead" / "tools" / "craft"
    deep.mkdir(parents=True)
    assert pickup_log.find_workspace_root(root) == root.resolve()
    assert pickup_log.find_workspace_root(deep) == root.resolve()


@pytest.mark.parametrize(
    "stray",
    [
        "not json at all",
        json.dumps([1, 2]),
        json.dumps({"group": "g", "slug": "s"}),
        json.dumps({"group": "g", "members": []}),
        json.dumps({"slug": "s", "members": []}),
    ],
)
def test_a_manifest_missing_camps_keys_is_skipped_and_the_walk_continues_upward(tmp_path, stray):
    root = tmp_path / "ws"
    _manifest(root)
    inner = root / "trailhead" / "tools"
    inner.mkdir(parents=True)
    (inner / "manifest.json").write_text(stray)
    assert pickup_log.find_workspace_root(inner) == root.resolve()


def test_no_qualifying_ancestor_gives_none(tmp_path):
    lone = tmp_path / "a" / "b"
    lone.mkdir(parents=True)
    assert pickup_log.find_workspace_root(lone) is None


def test_a_manifest_with_a_member_outside_its_directory_is_not_a_root(tmp_path):
    root = tmp_path / "ws"
    _manifest(root, member_paths=[root / "inside", tmp_path / "elsewhere"])
    assert pickup_log.find_workspace_root(root) is None


def test_a_member_that_reaches_outside_through_dotdot_or_a_symlink_is_not_a_root(tmp_path):
    root = tmp_path / "ws"
    (tmp_path / "elsewhere").mkdir()
    root.mkdir()
    (root / "link").symlink_to(tmp_path / "elsewhere")
    _manifest(root, member_paths=[root / "link"])
    assert pickup_log.find_workspace_root(root) is None
    _manifest(root, member_paths=[root / ".." / "elsewhere"])
    assert pickup_log.find_workspace_root(root) is None


def test_the_log_lives_in_the_workspace_root(tmp_path):
    assert pickup_log.log_path(tmp_path) == tmp_path / "craft-pickup.jsonl"


def test_valid_lines_come_back_in_file_order_with_every_field(tmp_path):
    lines = [
        _line(ritual="slice", milestone="start", spec="the-spec", at="t1"),
        _line(ritual="plan", milestone="wait", task="a-task", waiting="a check"),
        _line(ritual="execute", milestone="wrote", task="a-task"),
        _line(ritual="execute", milestone="end", task="a-task"),
    ]
    entries, skipped = pickup_log.read_log(_log(tmp_path, "\n".join(lines) + "\n"))
    assert skipped == 0
    assert [(e["ritual"], e["milestone"]) for e in entries] == [
        ("slice", "start"),
        ("plan", "wait"),
        ("execute", "wrote"),
        ("execute", "end"),
    ]
    assert entries[0]["spec"] == "the-spec" and entries[0]["at"] == "t1"
    assert entries[1]["waiting"] == "a check" and entries[1]["task"] == "a-task"


def test_a_missing_log_reads_as_empty(tmp_path):
    assert pickup_log.read_log(tmp_path / "nope.jsonl") == ([], 0)


def test_a_line_over_the_line_cap_is_skipped_and_counted_not_read(tmp_path):
    long = _line(task="a-task", waiting="x" * 500)
    text = _line(spec="one") + "\n" + long + "\n" + _line(spec="two") + "\n"
    entries, skipped = pickup_log.read_log(_log(tmp_path, text), max_line_bytes=200)
    assert [e["spec"] for e in entries] == ["one", "two"]
    assert skipped == 1


def test_a_line_exactly_at_the_line_cap_is_still_read(tmp_path):
    line = _line(spec="one")
    entries, skipped = pickup_log.read_log(
        _log(tmp_path, line + "\n"), max_line_bytes=len(line.encode())
    )
    assert len(entries) == 1 and skipped == 0


def test_content_past_the_byte_cap_is_counted_as_skipped_and_never_read(tmp_path):
    first = _line(spec="one")
    text = first + "\n" + _line(spec="two") + "\n" + _line(spec="three") + "\n"
    cap = len(first) + 1 + 5
    entries, skipped = pickup_log.read_log(_log(tmp_path, text), max_bytes=cap)
    assert [e["spec"] for e in entries] == ["one"]
    assert skipped == 1


def test_a_log_exactly_at_the_byte_cap_is_read_whole(tmp_path):
    text = _line(spec="one") + "\n"
    entries, skipped = pickup_log.read_log(_log(tmp_path, text), max_bytes=len(text.encode()))
    assert len(entries) == 1 and skipped == 0


UNREADABLE = [
    "{not json",
    "[1, 2]",
    '"a string"',
    json.dumps({"format": 2, "ritual": "slice", "milestone": "start"}),
    json.dumps({"format": "1", "ritual": "slice", "milestone": "start"}),
    json.dumps({"format": True, "ritual": "slice", "milestone": "start"}),
    json.dumps({"format": 1, "ritual": "brainstorm", "milestone": "start"}),
    json.dumps({"format": 1, "ritual": "slice", "milestone": "pause"}),
    json.dumps({"format": 1, "ritual": "slice"}),
    json.dumps({"format": 1, "ritual": "slice", "milestone": "start", "spec": "x"})[:-9],
]


@pytest.mark.parametrize("bad", UNREADABLE)
def test_an_unreadable_line_is_skipped_and_counted_between_good_ones(tmp_path, bad):
    text = _line(spec="a") + "\n" + bad + "\n" + _line(spec="b") + "\n"
    entries, skipped = pickup_log.read_log(_log(tmp_path, text))
    assert [e["spec"] for e in entries] == ["a", "b"]
    assert skipped == 1


def test_a_partial_last_line_with_no_newline_is_skipped_and_counted(tmp_path):
    whole = _line(spec="a")
    entries, skipped = pickup_log.read_log(_log(tmp_path, whole + "\n" + whole[:-6]))
    assert len(entries) == 1 and skipped == 1


def test_a_file_of_only_unreadable_lines_gives_no_entries_and_the_full_count(tmp_path):
    entries, skipped = pickup_log.read_log(_log(tmp_path, "\n".join(UNREADABLE)))
    assert entries == [] and skipped == len(UNREADABLE)


def test_an_end_line_of_an_unknown_format_is_not_an_entry_so_it_cannot_close_a_thread(tmp_path):
    text = _line(task="t") + "\n" + _line(format=2, milestone="end", task="t") + "\n"
    entries, skipped = pickup_log.read_log(_log(tmp_path, text))
    assert [e["milestone"] for e in entries] == ["start"]
    assert skipped == 1


UNSAFE = ["a;b", "../x", "spec/other", "-rf", "a\n", "a\nb", "", "x" * (pickup_log.MAX_NAME_LEN + 1), "a..b", 5, None]


@pytest.mark.parametrize("field", ["spec", "task"])
@pytest.mark.parametrize("bad", UNSAFE)
def test_an_unsafe_record_name_keeps_the_entry_and_flags_the_field(tmp_path, field, bad):
    entries, skipped = pickup_log.read_log(_log(tmp_path, _line(**{field: bad}) + "\n"))
    assert skipped == 0
    assert entries[0]["unsafe"] == [field]


@pytest.mark.parametrize("good", ["the-spec", "A_b.c-1", "x" * pickup_log.MAX_NAME_LEN])
def test_a_bare_record_name_is_not_flagged(tmp_path, good):
    entries, _ = pickup_log.read_log(_log(tmp_path, _line(spec=good, task=good) + "\n"))
    assert entries[0]["unsafe"] == []


def test_both_fields_unsafe_are_both_flagged_and_an_absent_field_is_not(tmp_path):
    both, _ = pickup_log.read_log(_log(tmp_path, _line(spec="a;b", task="c d") + "\n"))
    assert both[0]["unsafe"] == ["spec", "task"]
    none, _ = pickup_log.read_log(_log(tmp_path, _line() + "\n"))
    assert none[0]["unsafe"] == []


def test_clean_text_strips_control_characters_and_ansi_escapes():
    raw = "a\x1b[31mred\x1b[0m\x00b\x07c\x1b]0;title\x07d\x85e\x9b1mf\x7fg\nh\ti"
    assert pickup_log.clean_text(raw) == "aredbcdefghi"


def test_clean_text_keeps_printable_and_non_ascii_text():
    assert pickup_log.clean_text("café ✓ ok") == "café ✓ ok"


def test_clean_text_caps_length_at_the_limit_and_leaves_text_at_the_limit_alone():
    assert pickup_log.clean_text("x" * 10, limit=10) == "x" * 10
    assert pickup_log.clean_text("x" * 11, limit=10) == "x" * 10


def test_clean_text_caps_after_stripping_so_escapes_do_not_eat_the_budget():
    assert pickup_log.clean_text("\x1b[31m" + "x" * 10, limit=10) == "x" * 10
