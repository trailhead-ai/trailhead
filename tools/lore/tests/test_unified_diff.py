"""Round-trip, start-line refusal and stored-diff replay for the unified-diff appliers."""

import pytest

from lore.record import store as rs

CORPUS = [
    ("", "a\nb\n"),
    ("a\nb\n", ""),
    ("a\nb\n", "a\nb\n"),
    ("a\nb", "a\nc"),
    ("a\nb\n", "a\nb"),
    ("a\nb", "a\nb\n"),
    ("a\n-- x\n++ y\nz\n", "a\n-- q\n++ y\nz\n"),
    ("a\nb\n", "a\n-- b\n"),
    ("a\r\nb\r\nc\r\n", "a\r\nX\r\nc\r\n"),
    ("a\r\nb", "a\r\nc"),
    ("a\rb\nc\n", "A\rb\nc\n"),
    ("a\rb\nc\n", "a\rB\nc\n"),
    ("a\r", "b\r"),
    ("x\ny\r", "x\nz\r"),
    ("p\rq\rr\n", "p\rQ\rr\n"),
    ("a\r\nb\rc\n", "a\r\nb\rd\n"),
    ("a b\nc\n", "a b\nC\n"),
    ("a\x0cb\nc\n", "a\x0cB\nc\n"),
    ("a\x85b\nc\n", "a\x85b\nC\n"),
    ("a\x1eb\nc\n", "a\x1eb\nC\n"),
    ("a\x0c", "a\x0cb"),
    (
        "".join(f"l{i}\n" for i in range(40)),
        "".join(f"l{i}\nextra{i}\n" for i in range(5)) + "".join(f"l{i}\n" for i in range(5, 38)),
    ),
    (
        "".join(f"l{i}\n" for i in range(40)),
        "".join(f"l{i}\n" if i not in (2, 20, 37) else f"L{i}\n" for i in range(40)),
    ),
]


@pytest.mark.parametrize("old,new", CORPUS)
def test_apply_and_reverse_round_trip(old, new):
    diff = rs.make_unified_diff(old, new)
    assert rs.apply_unified_diff(old, diff) == (new, [])
    assert rs.reverse_unified_diff(new, diff) == old


def test_reverse_refuses_body_that_is_not_post_image():
    old, new = "a\nb\nc\nd\n", "a\nB\nc\nd\n"
    diff = rs.make_unified_diff(old, new)
    altered = "a\nB\nX\nd\n"
    with pytest.raises(rs.DiffRejectError):
        rs.reverse_unified_diff(altered, diff)
    assert altered == "a\nB\nX\nd\n"


def test_reverse_refuses_pre_image():
    old, new = "a\nb\nc\n", "a\nB\nc\n"
    with pytest.raises(rs.DiffRejectError):
        rs.reverse_unified_diff(old, rs.make_unified_diff(old, new))


ZERO_START = "--- a\n+++ b\n@@ -0,1 +0,1 @@\n-c\n+X\n"


def test_apply_refuses_zero_start_hunk():
    with pytest.raises(rs.DiffRejectError):
        rs.apply_unified_diff("a\nb\nc\n", ZERO_START)


def test_reverse_refuses_zero_start_hunk():
    with pytest.raises(rs.DiffRejectError):
        rs.reverse_unified_diff("a\nb\nX\n", ZERO_START)


def test_apply_zero_start_does_not_touch_last_line():
    body = "a\nb\nc\n"
    with pytest.raises(rs.DiffRejectError):
        rs.apply_unified_diff(body, ZERO_START)
    assert body == "a\nb\nc\n"


def test_pure_insertion_into_empty_body_applies_and_reverses():
    diff = "--- a\n+++ b\n@@ -0,0 +1,1 @@\n+hello\n"
    assert rs.apply_unified_diff("", diff) == ("hello\n", [])
    assert rs.reverse_unified_diff("hello\n", diff) == ""


def test_pure_deletion_to_empty_body_reverses_via_mirror_carve_out():
    diff = "--- a\n+++ b\n@@ -1,1 +0,0 @@\n-hello\n"
    assert rs.apply_unified_diff("hello\n", diff) == ("", [])
    assert rs.reverse_unified_diff("", diff) == "hello\n"


_ZERO_COUNT_BODY = "a\nb\nc\n"

# Literal ``diff -U0`` output: a zero-count side names the line after which the
# hunk applies, so ``@@ -L,0 +L+1,1 @@`` inserts after old line L.
_ZERO_COUNT_INSERTIONS = [
    pytest.param("--- a\n+++ b\n@@ -0,0 +1,1 @@\n+X\n", "X\na\nb\nc\n", id="top"),
    pytest.param("--- a\n+++ b\n@@ -1,0 +2,1 @@\n+X\n", "a\nX\nb\nc\n", id="middle"),
    pytest.param("--- a\n+++ b\n@@ -3,0 +4,1 @@\n+X\n", "a\nb\nc\nX\n", id="end"),
]

# ``diff -U0`` deletion of one line: the new side resumes after new line M.
_ZERO_COUNT_DELETIONS = [
    pytest.param("--- a\n+++ b\n@@ -1,1 +0,0 @@\n-a\n", "b\nc\n", id="top"),
    pytest.param("--- a\n+++ b\n@@ -2,1 +1,0 @@\n-b\n", "a\nc\n", id="middle"),
    pytest.param("--- a\n+++ b\n@@ -3,1 +2,0 @@\n-c\n", "a\nb\n", id="end"),
]


@pytest.mark.parametrize("diff,expected", _ZERO_COUNT_INSERTIONS)
def test_zero_count_insertion_lands_after_its_start_line_and_reverses(diff, expected):
    assert rs.apply_unified_diff(_ZERO_COUNT_BODY, diff) == (expected, [])
    assert rs.reverse_unified_diff(expected, diff) == _ZERO_COUNT_BODY


@pytest.mark.parametrize("diff,expected", _ZERO_COUNT_DELETIONS)
def test_zero_count_deletion_applies_and_reverses_to_the_original(diff, expected):
    assert rs.apply_unified_diff(_ZERO_COUNT_BODY, diff) == (expected, [])
    assert rs.reverse_unified_diff(expected, diff) == _ZERO_COUNT_BODY


# Literal ``/usr/bin/diff -U0`` output of Apple's BSD diff: its zero-count side
# starts at the line itself where GNU names the line before, so the other side's
# start decides where the hunk sits.
_APPLE_INSERTIONS = [
    pytest.param("--- a\n+++ b\n@@ -1,0 +1 @@\n+X\n", "X\na\nb\nc\n", id="top"),
    pytest.param("--- a\n+++ b\n@@ -1,0 +2 @@\n+X\n", "a\nX\nb\nc\n", id="middle"),
    pytest.param("--- a\n+++ b\n@@ -3,0 +4 @@\n+X\n", "a\nb\nc\nX\n", id="end"),
]

_APPLE_DELETIONS = [
    pytest.param("--- a\n+++ b\n@@ -1 +1,0 @@\n-a\n", "b\nc\n", id="top"),
    pytest.param("--- a\n+++ b\n@@ -2 +1,0 @@\n-b\n", "a\nc\n", id="middle"),
    pytest.param("--- a\n+++ b\n@@ -3 +2,0 @@\n-c\n", "a\nb\n", id="end"),
]


@pytest.mark.parametrize("diff,expected", _APPLE_INSERTIONS + _APPLE_DELETIONS)
def test_apple_zero_count_hunk_reverses_to_the_original(diff, expected):
    assert rs.reverse_unified_diff(expected, diff) == _ZERO_COUNT_BODY


@pytest.mark.parametrize("diff,expected", _APPLE_INSERTIONS + _APPLE_DELETIONS)
def test_apple_zero_count_hunk_lands_where_the_other_side_says(diff, expected):
    assert rs.apply_unified_diff(_ZERO_COUNT_BODY, diff) == (expected, [])


@pytest.mark.parametrize(
    "replay,body,diff",
    [
        pytest.param(
            rs.apply_unified_diff, _ZERO_COUNT_BODY, "--- a\n+++ b\n@@ -1,0 +3 @@\n+X\n", id="apply-starts-disagree"
        ),
        pytest.param(
            rs.apply_unified_diff, _ZERO_COUNT_BODY, "--- a\n+++ b\n@@ -2,0 +1 @@\n+X\n", id="apply-before-top"
        ),
        pytest.param(
            rs.reverse_unified_diff, "b\nc\n", "--- a\n+++ b\n@@ -3 +1,0 @@\n-a\n", id="reverse-starts-disagree"
        ),
    ],
)
def test_zero_count_hunk_whose_starts_disagree_is_refused(replay, body, diff):
    with pytest.raises(rs.DiffRejectError) as exc:
        replay(body, diff)
    assert exc.value.original_body == body


@pytest.mark.parametrize(
    "replay,body,diff",
    [
        pytest.param(rs.apply_unified_diff, "a\nb\nc", "--- a\n+++ b\n@@ -3,0 +4,1 @@\n+X\n", id="apply"),
        pytest.param(rs.reverse_unified_diff, "a\nb\nc", "--- a\n+++ b\n@@ -4,1 +3,0 @@\n-X\n", id="reverse"),
    ],
)
def test_zero_count_insertion_after_a_final_line_without_newline_is_refused(replay, body, diff):
    with pytest.raises(rs.DiffRejectError) as exc:
        replay(body, diff)
    assert exc.value.original_body == body


def test_zero_count_insertion_at_the_top_of_a_body_without_final_newline_applies_and_reverses():
    diff = "--- a\n+++ b\n@@ -0,0 +1 @@\n+X\n"
    assert rs.apply_unified_diff("c", diff) == ("X\nc", [])
    assert rs.reverse_unified_diff("X\nc", diff) == "c"


def _body_with_mid_body_separator(sep):
    lines = [f"l{i}\n" for i in range(12)]
    lines[3] = f"l3{sep}"
    return "".join(lines)


_SEPARATORS = [
    pytest.param("\x0c", id="form-feed"),
    pytest.param("\u2028", id="line-separator"),
]


@pytest.mark.parametrize("sep", _SEPARATORS)
def test_context_hunk_right_after_a_mid_body_separator_line_round_trips(sep):
    old = _body_with_mid_body_separator(sep)
    new = old.replace("l7\n", "L7\n")
    diff = rs.make_unified_diff(old, new)
    assert "@@ -5," in diff
    assert rs.apply_unified_diff(old, diff) == (new, [])
    assert rs.reverse_unified_diff(new, diff) == old


@pytest.mark.parametrize("sep", _SEPARATORS)
def test_zero_context_insertion_right_after_a_mid_body_separator_line_applies_and_reverses(sep):
    old = _body_with_mid_body_separator(sep)
    new = old.replace(f"l3{sep}", f"l3{sep}X\n")
    diff = "--- a\n+++ b\n@@ -4,0 +5 @@\n+X\n"
    assert rs.apply_unified_diff(old, diff) == (new, [])
    assert rs.reverse_unified_diff(new, diff) == old


@pytest.mark.parametrize(
    "body,diff,expected",
    [
        pytest.param("a\nb", "--- a\n+++ b\n@@ -1,0 +2 @@\n+X\n", "a\nX\nb", id="mid-body-with-unterminated-last-line"),
        pytest.param(
            "a\nb\x0c",
            "--- a\n+++ b\n@@ -2,0 +3 @@\n+X\n",
            "a\nb\x0cX\n",
            id="at-end-after-separator-terminated-line",
        ),
    ],
)
def test_zero_context_insertion_is_refused_only_after_a_last_line_with_no_line_ending(body, diff, expected):
    assert rs.apply_unified_diff(body, diff) == (expected, [])
    assert rs.reverse_unified_diff(expected, diff) == body


_REPLACE_THEN_INSERT = (
    "--- a\n+++ b\n@@ -1 +1,2 @@\n-a\n+A1\n+A2\n@@ -1,0 +3 @@\n+X\n"
)
_REPLACE_THEN_INSERT_RESULT = "A1\nA2\nX\nb\nc\n"
_INSERT_AFTER_SHRINK = (
    "--- a\n+++ b\n@@ -1,2 +1 @@\n-a\n-b\n+AB\n@@ -2,0 +2 @@\n+X\n"
)


def test_zero_count_hunk_after_a_growing_hunk_is_placed_by_the_running_offset():
    assert rs.apply_unified_diff(_ZERO_COUNT_BODY, _REPLACE_THEN_INSERT) == (
        _REPLACE_THEN_INSERT_RESULT,
        [],
    )
    assert rs.reverse_unified_diff(_REPLACE_THEN_INSERT_RESULT, _REPLACE_THEN_INSERT) == _ZERO_COUNT_BODY


def test_zero_count_hunk_after_a_shrinking_hunk_is_placed_by_the_running_offset():
    expected = "AB\nX\nc\n"
    assert rs.apply_unified_diff(_ZERO_COUNT_BODY, _INSERT_AFTER_SHRINK) == (expected, [])
    assert rs.reverse_unified_diff(expected, _INSERT_AFTER_SHRINK) == _ZERO_COUNT_BODY


def test_zero_count_insertion_of_blank_line_and_paragraph_keeps_the_blank_line():
    body = "para one\n\npara two\nend\n"
    diff = "--- a\n+++ b\n@@ -3,0 +4,2 @@\n+\n+para three\n"
    expected = "para one\n\npara two\n\npara three\nend\n"
    assert rs.apply_unified_diff(body, diff) == (expected, [])
    assert rs.reverse_unified_diff(expected, diff) == body


@pytest.mark.parametrize(
    "replay,diff",
    [
        pytest.param(rs.apply_unified_diff, "--- a\n+++ b\n@@ -4,0 +5,1 @@\n+X\n", id="apply-insertion"),
        pytest.param(rs.reverse_unified_diff, "--- a\n+++ b\n@@ -5,1 +4,0 @@\n-X\n", id="reverse-deletion"),
    ],
)
def test_zero_count_hunk_starting_past_the_end_of_the_body_is_refused(replay, diff):
    with pytest.raises(rs.DiffRejectError) as exc:
        replay(_ZERO_COUNT_BODY, diff)
    assert exc.value.original_body == _ZERO_COUNT_BODY


# Literal diffs emitted by the producer before the hardening.
STORED = [
    (
        "a\nb\nc\n",
        "a\nB\nc\n",
        "--- a\n+++ b\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n",
    ),
    (
        "a\x0cb\nc d\ne\n",
        "a\x0cb\nC d\ne\n",
        "--- a\n+++ b\n@@ -1,5 +1,5 @@\n a\x0c\n\\ No newline at end of file\n b\n"
        "-c \n\\ No newline at end of file\n+C \n\\ No newline at end of file\n d\n e\n",
    ),
]


@pytest.mark.parametrize("old,new,diff", STORED)
def test_previously_stored_diffs_apply_and_reverse(old, new, diff):
    assert rs.apply_unified_diff(old, diff) == (new, [])
    assert rs.reverse_unified_diff(new, diff) == old


# Context-only hunks match the body on both the old and the new side, so each
# passes its own verbatim check and only the relation between hunks can refuse it.
_LINES10 = "".join(f"l{i}\n" for i in range(1, 11))
_OVERLAPPING = (
    "--- a\n+++ b\n@@ -2,3 +2,3 @@\n l2\n l3\n l4\n@@ -3,3 +3,3 @@\n l3\n l4\n l5\n"
)
_OUT_OF_ORDER = (
    "--- a\n+++ b\n@@ -5,2 +5,2 @@\n l5\n l6\n@@ -2,2 +2,2 @@\n l2\n l3\n"
)
_ADJACENT = (
    "--- a\n+++ b\n@@ -2,2 +2,2 @@\n l2\n l3\n@@ -4,2 +4,2 @@\n l4\n l5\n"
)


@pytest.mark.parametrize("replay", [rs.apply_unified_diff, rs.reverse_unified_diff])
def test_overlapping_hunks_are_refused(replay):
    with pytest.raises(rs.DiffRejectError) as exc:
        replay(_LINES10, _OVERLAPPING)
    assert [h for h, _ in exc.value.rejected] == ["@@ -3,3 +3,3 @@"]
    assert "overlaps" in exc.value.rejected[0][1]


@pytest.mark.parametrize("replay", [rs.apply_unified_diff, rs.reverse_unified_diff])
def test_out_of_order_hunks_are_refused(replay):
    with pytest.raises(rs.DiffRejectError) as exc:
        replay(_LINES10, _OUT_OF_ORDER)
    assert [h for h, _ in exc.value.rejected] == ["@@ -2,2 +2,2 @@"]
    assert "out of order" in exc.value.rejected[0][1]


@pytest.mark.parametrize("replay", [rs.apply_unified_diff, rs.reverse_unified_diff])
def test_touching_hunks_are_not_overlapping(replay):
    result = replay(_LINES10, _ADJACENT)
    assert (result[0] if isinstance(result, tuple) else result) == _LINES10


BLANK_BODY = "para one\n\npara two\n"
BLANK_APPENDED = "para one\n\npara two\npara three\n"
BLANK_HEADER = "--- a\n+++ b\n@@ -1,3 +1,4 @@\n"


def test_empty_line_inside_open_hunk_reads_as_blank_context():
    diff = BLANK_HEADER + " para one\n\n para two\n+para three\n"
    assert rs.apply_unified_diff(BLANK_BODY, diff) == (BLANK_APPENDED, [])


def test_space_blank_context_line_gives_same_result_as_empty_line():
    spaced = BLANK_HEADER + " para one\n \n para two\n+para three\n"
    bare = BLANK_HEADER + " para one\n\n para two\n+para three\n"
    assert rs.apply_unified_diff(BLANK_BODY, spaced) == rs.apply_unified_diff(BLANK_BODY, bare)
    assert rs.apply_unified_diff(BLANK_BODY, spaced) == (BLANK_APPENDED, [])


def test_empty_lines_after_closed_hunk_change_nothing():
    diff = BLANK_HEADER + " para one\n \n para two\n+para three\n\n\n"
    assert rs.apply_unified_diff(BLANK_BODY, diff) == (BLANK_APPENDED, [])


def test_empty_line_context_over_text_is_rejected_as_mismatch():
    body = "para one\ntext\npara two\n"
    diff = BLANK_HEADER + " para one\n\n para two\n+para three\n"
    with pytest.raises(rs.DiffRejectError):
        rs.apply_unified_diff(body, diff)
