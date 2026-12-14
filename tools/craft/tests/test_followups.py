"""Tests for the `## Follow-ups` section parser."""

from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
import followups  # noqa: E402


def entry(id_="F1", status="open", extra="", title="Short title", where="`a/b.py`"):
    return (
        f"- **{id_}.** {title}\n"
        f"  - status: {status}\n"
        "  - what: something is wrong\n"
        f"  - where: {where}\n"
        "  - found: during review\n"
        f"{extra}"
    )


def doc(section_body: str, before="# Spec\n\nprose\n\n", after="") -> str:
    return f"{before}## Follow-ups\n\n{section_body}{after}"


def test_no_section_yields_zero_entries():
    assert followups.parse_followups("# Spec\n\n## Slices\n\n- x\n") == []


def test_empty_section_yields_zero_entries():
    assert followups.parse_followups(doc("")) == []


def test_open_entry_parses_every_field():
    [e] = followups.parse_followups(doc(entry(extra="  - from: task/some-task_1.x\n")))
    assert (e.id, e.title, e.status_kind, e.status_detail) == ("F1", "Short title", "open", None)
    assert (e.what, e.where, e.found, e.from_) == (
        "something is wrong",
        ("a/b.py",),
        "during review",
        "task/some-task_1.x",
    )


def _line(key, value):
    return f"  - {key}: {value}\n"


def _parse_one(extra="", **kw):
    [e] = followups.parse_followups(doc(entry(extra=extra, **kw)))
    return e


def _refused(body, fragment=None):
    with pytest.raises(followups.FollowupsError) as ei:
        followups.parse_followups(body)
    assert ei.value.reason_code == "malformed-entry"
    if fragment is not None:
        assert fragment in str(ei.value)
    return str(ei.value)


def test_verdict_severity_and_category_lines_parse_into_their_fields():
    e = _parse_one(_line("verdict", "keep") + _line("severity", "high") + _line("category", "data exposure"))
    assert (e.verdicts, e.severity, e.category) == ((("keep", None),), "high", "data exposure")
    assert (e.what, e.where, e.found, e.status_kind) == ("something is wrong", ("a/b.py",), "during review", "open")


def test_several_verdict_lines_keep_document_order_and_the_last_governs():
    body = doc(
        entry(
            "F1",
            extra=_line("verdict", "drop: not worth it")
            + _line("verdict", "restored by operator")
            + _line("verdict", "merge into F2: same cause")
            + _line("verdict", "kept by operator"),
        )
        + entry("F2")
    )
    e = followups.parse_followups(body)[0]
    assert e.verdicts == (
        ("drop", "not worth it"),
        ("restored by operator", None),
        ("merge", "F2: same cause"),
        ("kept by operator", None),
    )
    assert e.governing_verdict == ("kept by operator", None)


@pytest.mark.parametrize(
    "extra,governing",
    [
        ("", None),
        (_line("verdict", "keep"), ("keep", None)),
        (_line("verdict", "keep") + _line("verdict", "drop: gone"), ("drop", "gone")),
    ],
)
def test_governing_verdict_is_the_last_verdict_and_none_when_unchecked(extra, governing):
    e = _parse_one(extra)
    assert e.governing_verdict == governing
    assert (e.verdicts == ()) == (governing is None)
    assert (e.severity, e.category) == (None, None)


@pytest.mark.parametrize(
    "value,verdict",
    [
        ("keep", ("keep", None)),
        ("drop: duplicate of F9", ("drop", "duplicate of F9")),
        ("kept by operator", ("kept by operator", None)),
        ("restored by operator", ("restored by operator", None)),
    ],
)
def test_every_verdict_form_parses(value, verdict):
    assert _parse_one(_line("verdict", value)).verdicts == (verdict,)


def test_a_merge_verdict_into_a_later_entry_of_the_section_parses():
    body = doc(entry("F1", extra=_line("verdict", "merge into F2: same cause")) + entry("F2"))
    assert followups.parse_followups(body)[0].verdicts == (("merge", "F2: same cause"),)


@pytest.mark.parametrize("value", ["critical", "high", "medium", "low", "informational"])
def test_every_severity_value_parses(value):
    assert _parse_one(_line("severity", value)).severity == value


@pytest.mark.parametrize(
    "value",
    [
        "authentication", "authorization", "injection", "secrets",
        "data exposure", "integrity", "availability", "other",
    ],
)
def test_every_category_value_parses(value):
    assert _parse_one(_line("category", value)).category == value


@pytest.mark.parametrize(
    "key,value",
    [
        ("verdict", "drop"),
        ("verdict", "drop:"),
        ("verdict", "drop:   "),
        ("verdict", "merge into F2:"),
        ("verdict", "merge into F0: x"),
        ("verdict", "merge into task/x: reason"),
        ("verdict", "merge into F2 same cause"),
        ("verdict", "keep: because"),
        ("verdict", "kept"),
        ("verdict", ""),
        ("severity", "urgent"),
        ("severity", "High"),
        ("severity", ""),
        ("category", "crypto"),
        ("category", "data-exposure"),
        ("category", ""),
    ],
)
def test_a_value_outside_its_closed_set_is_malformed_entry(key, value):
    body = doc(entry("F1", extra=_line(key, value)) + entry("F2"))
    _refused(body, "F1")


@pytest.mark.parametrize(
    "key,allowed",
    [
        (
            "verdict",
            ["keep", "drop: <reason>", "merge into F<n>: <reason>", "kept by operator", "restored by operator"],
        ),
        ("severity", ["critical", "high", "medium", "low", "informational"]),
        (
            "category",
            ["authentication", "authorization", "injection", "secrets", "data exposure", "integrity",
             "availability", "other"],
        ),
    ],
)
def test_the_refusal_names_the_entry_and_lists_the_allowed_values(key, allowed):
    message = _refused(doc(entry("F7", extra=_line(key, "bogus"))))
    assert "F7" in message
    for value in allowed:
        assert value in message


@pytest.mark.parametrize("key,value", [("severity", "high"), ("category", "secrets")])
def test_a_second_severity_or_category_line_is_malformed_entry(key, value):
    _refused(doc(entry(extra=_line(key, value) + _line(key, value))), key)


def test_a_repeated_field_other_than_verdict_is_still_refused():
    _refused(doc(entry(extra=_line("from", "task/a") + _line("from", "task/b"))), "from")


@pytest.mark.parametrize("target", ["F1", "F9"])
def test_a_merge_into_itself_or_a_missing_entry_is_malformed_entry(target):
    body = doc(entry("F1", extra=_line("verdict", f"merge into {target}: same cause")) + entry("F2"))
    _refused(body, "F1")


def test_a_merge_target_outside_the_section_is_refused_even_when_the_spec_names_it_elsewhere():
    body = doc(entry("F1", extra=_line("verdict", "merge into F2: x")), after="\n## Slices\n\n- **F2.** nope\n")
    _refused(body, "F2")


@pytest.mark.parametrize(
    "reason",
    [
        "bad\x07bell",
        "tab\tinside",
        "nul\x00byte",
        "reason\x0b",
        "\x1freason",
        "c1\x85mid",
        "bidi\u202eover",
        "\u202ereason",
        "reason\u2028",
    ],
)
def test_a_verdict_reason_with_a_control_character_is_malformed_entry(reason):
    _refused(doc(entry("F1", extra=_line("verdict", f"drop: {reason}")) + entry("F2")), "F1")
    _refused(doc(entry("F1", extra=_line("verdict", f"merge into F2: {reason}")) + entry("F2")), "F1")


@pytest.mark.parametrize(
    "codepoint",
    [
        0xA0,
        0x2007,
        0x202F,
        0x3000,
        0x34F,
        0x115F,
        0x1160,
        0x3164,
        0xFFA0,
        0x2800,
        0x17B4,
        0x180E,
        0xFE0F,
        0xE0100,
        0x2D7F,
        0x16FE4,
    ],
)
def test_a_verdict_reason_with_a_blank_rendering_character_is_malformed_entry_naming_its_code_point(codepoint):
    named = f"U+{codepoint:04X}"
    reason = f"looks fine{chr(codepoint)}here"
    for verdict in (f"drop: {reason}", f"merge into F2: {reason}"):
        message = _refused(doc(entry("F1", extra=_line("verdict", verdict)) + entry("F2")), "F1")
        assert named in message


def test_a_verdict_reason_with_plain_spaces_and_accented_letters_still_parses():
    assert _parse_one(_line("verdict", "drop: café ready")).verdicts == (("drop", "café ready"),)


@pytest.mark.parametrize("length,ok", [(500, True), (501, False)])
def test_a_verdict_reason_over_500_characters_is_refused_at_the_boundary(length, ok):
    extra = _line("verdict", "drop: " + "r" * length)
    if ok:
        assert _parse_one(extra).verdicts == (("drop", "r" * length),)
    else:
        _refused(doc(entry(extra=extra)), "500")


def test_a_reason_containing_colons_parses_whole():
    e = _parse_one(_line("verdict", "drop: see note: it said: no"))
    assert e.verdicts == (("drop", "see note: it said: no"),)


def test_the_new_lines_may_appear_in_any_order_among_the_other_fields():
    text = (
        "- **F1.** Short title\n"
        "  - severity: low\n"
        "  - found: during review\n"
        "  - verdict: keep\n"
        "  - from: task/a\n"
        "  - category: other\n"
        "  - where: `a/b.py`\n"
        "  - verdict: kept by operator\n"
        "  - what: something is wrong\n"
        "  - status: folded into task/x\n"
    )
    [e] = followups.parse_followups(doc(text))
    assert (e.status_kind, e.status_detail, e.what, e.where, e.found, e.from_) == (
        "folded", "task/x", "something is wrong", ("a/b.py",), "during review", "task/a",
    )
    assert (e.verdicts, e.severity, e.category) == ((("keep", None), ("kept by operator", None)), "low", "other")


def test_from_is_optional():
    [e] = followups.parse_followups(doc(entry()))
    assert e.from_ is None


@pytest.mark.parametrize(
    "status,kind,detail",
    [
        ("open", "open", None),
        ("folded into task/x", "folded", "task/x"),
        ("done by task/x", "done", "task/x"),
        ("dropped: not worth it", "dropped", "not worth it"),
    ],
)
def test_each_status_form_parses(status, kind, detail):
    [e] = followups.parse_followups(doc(entry(status=status)))
    assert (e.status_kind, e.status_detail) == (kind, detail)


def test_multiple_where_paths_parse_in_order():
    [e] = followups.parse_followups(doc(entry(where="`a/b.py`, `c.md`")))
    assert e.where == ("a/b.py", "c.md")


def test_entries_come_back_in_document_order():
    body = doc(entry("F2") + entry("F1") + entry("F10"))
    assert [e.id for e in followups.parse_followups(body)] == ["F2", "F1", "F10"]


def test_section_ends_at_next_heading():
    body = doc(entry(), after="\n## Slices\n\n- not a followup\n")
    assert [e.id for e in followups.parse_followups(body)] == ["F1"]


def test_fenced_code_inside_section_is_ignored():
    body = doc(entry() + "\n```\nstray prose\n- **F9.** fake\n```\n")
    assert [e.id for e in followups.parse_followups(body)] == ["F1"]


def test_html_comment_inside_section_is_ignored():
    body = doc(entry() + "\n<!--\nstray prose\n- **F9.** fake\n-->\n")
    assert [e.id for e in followups.parse_followups(body)] == ["F1"]


def test_heading_inside_fence_is_not_the_section():
    body = "```\n## Follow-ups\n" + entry() + "```\n"
    assert followups.parse_followups(body) == []


def test_field_parse_is_linear_on_a_huge_interior_space_run():
    hostile = entry().replace("something is wrong", "a" + " " * 200_000 + "b")
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import followups; "
        "e = followups.parse_followups(sys.stdin.read()); print(len(e))"
    )
    res = subprocess.run(
        [sys.executable, "-c", code, str(SCRIPTS_DIR)],
        input=doc(hostile),
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert res.stdout.strip() == "1", res.stderr


def test_field_value_is_stripped_of_surrounding_blanks():
    e = followups.parse_followups(doc(entry().replace("something is wrong", "\t x  y \t")))
    assert e[0].what == "x  y"


def test_unmarked_prose_in_section_is_an_error():
    with pytest.raises(followups.FollowupsError) as ei:
        followups.parse_followups(doc(entry() + "\nstray words\n"))
    assert ei.value.reason_code == "malformed-entry"
    assert "Follow-ups" in str(ei.value)


def test_prose_before_first_entry_is_an_error():
    with pytest.raises(followups.FollowupsError) as ei:
        followups.parse_followups(doc("intro words\n" + entry()))
    assert ei.value.reason_code == "malformed-entry"


def test_duplicate_unmasked_heading_is_an_error():
    body = doc(entry()) + "\n## Slices\n\n## Follow-ups\n\n" + entry("F2")
    with pytest.raises(followups.DuplicateHeadingError):
        followups.parse_followups(body)


def test_excise_section_removes_only_the_section():
    body = doc(entry(), before="# Spec\n\nprose\n\n", after="\n## Slices\n\n- x\n")
    assert followups.excise_section(body) == "# Spec\n\nprose\n\n## Slices\n\n- x"


def test_excise_section_without_section_only_trims_trailing_whitespace():
    assert followups.excise_section("# Spec\n\nprose\n\n\n") == "# Spec\n\nprose"


@pytest.mark.parametrize(
    "entry_id,title,what,where,found,severity,category,verdicts",
    [
        ("F1", "Short title", "something is wrong", ("a/b.py",), "during review", None, None, ()),
        ("F12", "Pipe | in title", "a | b", ("x.py", "dir/y.py", "z/w.md"), "while building task/x", None, None, ()),
        ("F3", "Tabs\tand `ticks`", "uses `code` here", ("p.py",), "found: with colon", None, None, ()),
        ("F4", "Rated", "w", ("a.py",), "f", "medium", "injection", ()),
        ("F5", "Severity only", "w", ("a.py",), "f", "informational", None, ()),
        ("F6", "Category only", "w", ("a.py",), "f", None, "data exposure", ()),
        ("F7", "Kept", "w", ("a.py",), "f", None, None, (("keep", None),)),
        ("F8", "Dropped", "w", ("a.py",), "f", None, None, (("drop", "see note: café ready"),)),
        ("F10", "Operator kept", "w", ("a.py",), "f", "low", "other", (("drop", "weak"), ("kept by operator", None))),
        ("F11", "Restored", "w", ("a.py",), "f", None, None, (("restored by operator", None),)),
    ],
)
def test_compose_entry_round_trips_every_field(entry_id, title, what, where, found, severity, category, verdicts):
    text = followups.compose_entry(
        entry_id, title, what, where, found, severity=severity, category=category, verdicts=verdicts
    )
    [e] = followups.parse_followups(f"## Follow-ups\n\n{text}\n")
    assert (e.id, e.title, e.status_kind, e.status_detail) == (entry_id, title, "open", None)
    assert (e.what, e.where, e.found, e.from_) == (what, tuple(where), found, None)
    assert (e.severity, e.category) == (severity, category)
    assert e.verdicts == tuple(verdicts)
    assert e.governing_verdict == (verdicts[-1] if verdicts else None)
    assert ("  - severity:" in text) == (severity is not None) and ("  - category:" in text) == (category is not None)


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", "a\n- **F9.** forged"),
        ("what", "x\n  - status: done by task/y"),
        ("found", "x\r  - what: forged"),
        ("what", ""),
        ("where", ("../escape.py",)),
        ("where", ()),
        ("entry_id", "F0"),
        ("title", " leading"),
        ("severity", "urgent"),
        ("category", "memory"),
        ("verdicts", (("drop", "bad\x07bell"),)),
        ("verdicts", (("drop", "line one\nline two"),)),
        ("verdicts", (("drop", " leading space"),)),
        ("verdicts", (("shrug", None),)),
    ],
)
def test_compose_entry_refuses_input_the_parser_would_misread(field, value):
    args = dict(entry_id="F1", title="t", what="w", where=("a.py",), found="f")
    args[field] = value
    with pytest.raises(followups.FollowupsError) as ei:
        followups.compose_entry(**args)
    if field == "verdicts":
        assert ei.value.reason_code == "malformed-entry"


@pytest.mark.parametrize("reason", ["ok\u3164", "plain\u2d7f"])
def test_an_existing_dropped_status_reason_the_write_check_would_refuse_still_parses(reason):
    with pytest.raises(followups.FollowupsError):
        followups.check_reason(reason, "F1")
    [e] = followups.parse_followups(doc(entry(status=f"dropped: {reason}")))
    assert (e.status_kind, e.status_detail) == ("dropped", reason)


def _composed(id_="F2"):
    return followups.compose_entry(id_, "New one", "new what", ("n.py",), "new found")


def test_append_entry_creates_section_at_end_and_keeps_prior_body():
    prior = "# Spec\n\nprose\n\n## Slices\n\n- x\n"
    out = followups.append_entry(prior, _composed("F1"))
    assert out == prior.rstrip("\n") + "\n\n## Follow-ups\n\n" + _composed("F1") + "\n"
    [e] = followups.parse_followups(out)
    assert (e.id, e.title) == ("F1", "New one")
    assert followups.section_is_last(out)
    assert followups.excise_section(out) == prior.rstrip("\n")


def test_append_entry_lands_after_last_entry_past_trailing_blanks():
    prior = doc(entry("F1")) + "\n\n"
    out = followups.append_entry(prior, _composed())
    assert [e.id for e in followups.parse_followups(out)] == ["F1", "F2"]
    assert out.endswith("\n\n")
    assert out.startswith(prior.rstrip("\n"))


def test_append_entry_splices_inside_a_section_that_is_not_last():
    after = "\n## Notes\n\ntail text\n"
    prior = doc(entry("F1"), after=after)
    out = followups.append_entry(prior, _composed())
    assert [e.id for e in followups.parse_followups(out)] == ["F1", "F2"]
    assert out.endswith(after)
    assert out.startswith(doc("", before="# Spec\n\nprose\n\n").rstrip("\n"))


def test_append_entry_leaves_outside_section_byte_identical():
    before = "# Spec\r\n\r\nwith  trailing   \r\n\r\n"
    after = "\n## Notes\n\n  odd   spacing  \n"
    prior = doc(entry("F1"), before=before, after=after)
    out = followups.append_entry(prior, _composed())
    assert followups.excise_section(out) == followups.excise_section(prior)
    assert out.endswith(after)


def test_append_entry_on_duplicate_heading_raises():
    prior = doc(entry("F1")) + "\n## Follow-ups\n\n"
    with pytest.raises(followups.DuplicateHeadingError):
        followups.append_entry(prior, _composed())


def test_a_since_that_is_not_a_calendar_date_is_malformed_since():
    with pytest.raises(followups.FollowupsError) as ei:
        followups.parse_followups(doc(entry(extra=_line("since", "2026-02-30"))))
    assert ei.value.reason_code == "malformed-since"


@pytest.mark.parametrize("since", [None, date(2026, 12, 13)])
def test_compose_entry_writes_since_only_when_given_and_it_reads_back(since):
    text = followups.compose_entry("F1", "t", "w", ("a.py",), "f", since=since, verdicts=(("keep", None),))
    [e] = followups.parse_followups(f"## Follow-ups\n\n{text}\n")
    assert (e.since, e.verdicts, e.status_kind) == (since, (("keep", None),), "open")


@pytest.mark.parametrize("stage", ["prove", "use", "harden"])
def test_a_stage_line_parses_into_its_field(stage):
    assert _parse_one(extra=_line("stage", stage)).stage == stage


@pytest.mark.parametrize("extra", [_line("stage", "ship"), _line("stage", "use") + _line("stage", "harden")],
                         ids=["unknown-stage", "second-stage-line"])
def test_a_stage_line_outside_the_stages_or_repeated_is_malformed_entry(extra):
    _refused(doc(entry(extra=extra)), "stage")


@pytest.mark.parametrize("stage", [None, "harden"])
def test_compose_entry_writes_stage_only_when_given_and_it_reads_back(stage):
    text = followups.compose_entry("F1", "t", "w", ("a.py",), "f", stage=stage)
    [e] = followups.parse_followups(f"## Follow-ups\n\n{text}\n")
    assert e.stage == stage
    assert ("  - stage:" in text) == (stage is not None)
