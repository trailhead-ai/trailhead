"""authored_content: a record's body minus its kind's pipeline-maintained sections."""

import pytest

from lore.record.sections import authored_content, section_changed
from lore.record.store import neutralize_fences


def same(kind, before, after):
    return authored_content(kind, before) == authored_content(kind, after)


PLAN = "# Spec\n\nIntent paragraph.\n"
LEDGER = "## Follow-ups\n\n- F1 `lesson/one`, raised 2026-01-01\n"


def test_line_appended_inside_followups_is_pipeline():
    before = PLAN + "\n" + LEDGER
    after = before + "- F2 `lesson/two`, raised 2026-01-02\n"
    assert same("spec", before, after)


@pytest.mark.parametrize("prior", [PLAN, PLAN.rstrip("\n")])
@pytest.mark.parametrize("sep", ["\n", "\n\n", ""])
def test_first_ever_followups_appended_is_pipeline(prior, sep):
    lead = "" if (sep == "" and prior.endswith("\n")) else sep or "\n"
    assert same("spec", prior, prior + lead + LEDGER)


def test_changed_line_inside_followups_entry_is_pipeline():
    before = PLAN + "\n" + LEDGER
    after = before.replace("raised 2026-01-01", "folded into task/two")
    assert same("spec", before, after)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(
            "Intro line A\n## Follow-ups\n- x\n",
            "Intro line B\n## Follow-ups\n- x\n",
            id="change_one_line_above_followups_is_authored",
        ),
        pytest.param(
            "```\n## Follow-ups\n```\nauthored A\n",
            "```\n## Follow-ups\n```\nauthored B\n",
            id="followups_heading_inside_fence_is_not_a_boundary",
        ),
        pytest.param(
            "~~~\n## Follow-ups\nfenced A\n~~~\n",
            "~~~\n## Follow-ups\nfenced B\n~~~\n",
            id="text_inside_fence_that_mentions_followups_is_authored",
        ),
        pytest.param(
            "<!--\n## Follow-ups\n-->\nauthored A\n",
            "<!--\n## Follow-ups\n-->\nauthored B\n",
            id="followups_heading_inside_comment_is_not_a_boundary",
        ),
        pytest.param(
            "Intro\u2028## Follow-ups\n- a\n",
            "Intro\u2028## Follow-ups\n- a\n- b\n",
            id="unicode_line_separators_do_not_anchor_a_heading",
        ),
    ],
)
def test_change_outside_the_followups_section_is_authored(before, after):
    assert not same("spec", before, after)


def test_change_after_following_h2_is_authored():
    before = LEDGER + "\n## Other\n\nProse A\n"
    after = LEDGER + "\n## Other\n\nProse B\n"
    assert not same("spec", before, after)


def test_h3_inside_followups_ends_the_section():
    before = LEDGER + "### Revised AC3\n\nText A\n"
    after = LEDGER + "### Revised AC3\n\nText B\n"
    assert not same("spec", before, after)


def test_unterminated_comment_hides_later_followups_heading():
    before = "<!-- never closed\n" + LEDGER
    after = before + "- F2 two\n"
    assert not same("spec", before, after)


def test_terminated_comment_does_not_hide_later_followups_heading():
    before = "<!-- closed -->\n" + LEDGER
    after = before + "- F2 two\n"
    assert same("spec", before, after)


def test_sections_are_found_on_the_text_the_guard_compares():
    tagged = "<external-memory\n>\nauthored\n" + LEDGER + "<external-memory>\n"
    grown = tagged + "- F2 two\n"
    for body in (tagged, grown, PLAN + "\n" + LEDGER):
        assert authored_content("spec", neutralize_fences(body)) == neutralize_fences(
            authored_content("spec", body)
        )
    assert same("spec", neutralize_fences(tagged), neutralize_fences(grown))
    edited = tagged.replace("authored", "edited")
    assert not same("spec", neutralize_fences(tagged), neutralize_fences(edited))


@pytest.mark.parametrize("heading", ["## follow-ups", "## FOLLOW-UPS", "## Follow-ups"])
def test_heading_is_case_insensitive(heading):
    before = f"{PLAN}\n{heading}\n- a\n"
    after = f"{PLAN}\n{heading}\n- a\n- b\n"
    assert same("spec", before, after)


@pytest.mark.parametrize(
    "heading",
    [
        " ## Follow-ups",
        "  ## Follow-ups",
        "text ## Follow-ups",
        "See the ## Follow-ups list",
        "## Follow-ups (out of scope)",
        "### Follow-ups",
    ],
)
def test_indented_inline_or_near_miss_mention_is_not_a_section(heading):
    before = f"{PLAN}\n{heading}\n- a\n"
    after = f"{PLAN}\n{heading}\n- a\n- b\n"
    assert not same("spec", before, after)


@pytest.mark.parametrize("kind", ["task", "lesson", "decision", "adr", "area", "unknown-kind"])
def test_other_kinds_are_returned_unchanged(kind):
    body = PLAN + "\n" + LEDGER + "  \n\n"
    assert authored_content(kind, body) == body


@pytest.mark.parametrize("eol", ["\r\n", "\r", "\n"])
def test_commonmark_line_endings(eol):
    def b(*lines):
        return eol.join(lines) + eol

    before = b("# Spec", "", "Intro", "## Follow-ups", "- one")
    after = b("# Spec", "", "Intro", "## Follow-ups", "- one", "- two")
    assert same("spec", before, after)
    assert not same("spec", before, b("# Spec", "", "Intro B", "## Follow-ups", "- one"))


def test_empty_body():
    assert authored_content("spec", "") == ""
    assert same("spec", "", "## Follow-ups\n- a\n")


def test_body_that_is_only_the_heading():
    assert same("spec", "## Follow-ups", "## Follow-ups\n- a")
    assert same("spec", "## Follow-ups", "")


def test_duplicate_followups_headings_fail_closed():
    before = PLAN + "\n" + LEDGER + "\nhidden A\n\n## Follow-ups\nmore\n"
    after = PLAN + "\n" + LEDGER + "\nhidden B\n\n## Follow-ups\nmore\n"
    assert not same("spec", before, after)
    single = PLAN + "\n" + LEDGER
    assert not same("spec", single + "\n## Follow-ups\n- dup\n", single + "\n## Follow-ups\n- other\n")


def test_unterminated_fence_hides_later_heading():
    before = "```\nopen\n" + LEDGER
    after = before + "- more\n"
    assert not same("spec", before, after)


def test_authored_text_survives_in_output():
    out = authored_content("spec", PLAN + "\n" + LEDGER + "\n## Other\n\nkeep me\n")
    assert "Intent paragraph." in out and "keep me" in out
    assert "lesson/one" not in out


def test_four_space_indented_hash_line_does_not_end_the_section():
    before = LEDGER + "    # wrapped entry text\n- b\n"
    assert same("spec", before, before + "- c\n")


def test_three_space_indented_heading_ends_the_section():
    before = LEDGER + "   ## Other\n\nProse A\n"
    assert not same("spec", before, before.replace("Prose A", "Prose B"))


def test_followups_change_alongside_authored_change_is_authored():
    before = PLAN + "\n" + LEDGER
    after = PLAN.replace("Intent", "Changed intent") + "\n" + LEDGER + "- F2 two\n"
    assert not same("spec", before, after)


FU = "## Follow-ups"
FU_BODY = PLAN + "\n## Follow-ups\n\n- F1 one\n"


def test_section_changed_is_false_for_identical_bodies_and_when_absent_in_both():
    assert not section_changed(FU_BODY, FU_BODY, FU)
    assert not section_changed(PLAN, PLAN + "\nmore intro\n", FU)


def test_section_changed_sees_an_existing_section_edited_extended_or_removed():
    assert section_changed(FU_BODY, FU_BODY + "- F2 two\n", FU)
    assert section_changed(FU_BODY, FU_BODY.replace("F1 one", "F1 uno"), FU)
    assert section_changed(FU_BODY, PLAN, FU)


def test_section_changed_sees_the_section_created_from_nothing():
    assert section_changed(PLAN, FU_BODY, FU)


def test_section_changed_ignores_blank_lines_before_the_next_section():
    grown = FU_BODY + "\n## Notes\n\n- a\n"
    assert not section_changed(FU_BODY, grown, FU)
    assert not section_changed(FU_BODY.rstrip("\n"), FU_BODY, FU)


def test_section_changed_ignores_edits_outside_the_section_and_other_sections():
    other = FU_BODY + "\n## Notes\n\n- a\n"
    assert not section_changed(other, other.replace("- a", "- b"), FU)
    assert not section_changed(FU_BODY, FU_BODY.replace("Intent", "Changed intent"), FU)


def test_section_changed_ends_the_section_at_the_next_heading():
    before = FU_BODY + "\n## Notes\n\nx\n"
    assert not section_changed(before, before.replace("x", "y"), FU)


def test_section_changed_is_ambiguity_closed_when_a_heading_repeats_and_bodies_differ():
    twice = FU_BODY + "\n## Follow-ups\n\n- F9 stray\n"
    assert section_changed(twice, twice.replace("F9 stray", "F9 other"), FU)
    assert section_changed(twice, twice.replace("Intent", "Changed"), FU)
    assert not section_changed(twice, twice, FU)


def test_section_changed_ignores_a_heading_hidden_in_a_fence():
    hidden = PLAN + "\n```\n## Follow-ups\n- F1\n```\n"
    assert not section_changed(hidden, hidden.replace("- F1", "- F2"), FU)


_DECISIONS = (
    "## Decisions\n\n"
    "- **D1.** The export is named `report.csv`, per AC3 \u2192 AC1, AC2\n"
    "- **D2.** Keep the legacy flag \u2192 Dropped \u2014 the operator rejected it\n"
)
_SPEC_HEAD = "# Spec\n\nintro\n\n## Acceptance Criteria\n\n- **AC1.** first\n\n"
_FOLLOWUPS = "## Follow-ups\n\n- F1 check the dashboard once\n"


def _ready_spec(followups, decisions):
    """A spec body in section order; ``decisions`` is None, 'before' or 'after' the follow-ups."""
    parts = [_SPEC_HEAD]
    if decisions == "before":
        parts.append(_DECISIONS + "\n")
    parts.append(followups)
    if decisions == "after":
        parts += ["\n", _DECISIONS]
    return "".join(parts)


# ---------------------------------------------------------------- Decisions section is authored


@pytest.mark.parametrize("decisions", [None, "before", "after"])
def test_followups_edits_keep_authored_content_equal_whatever_the_decisions_section(decisions):
    before = _ready_spec(_FOLLOWUPS, decisions)
    after = _ready_spec(_FOLLOWUPS + "- F2 and the logs\n", decisions)
    assert before != after
    assert same("spec", before, after)


@pytest.mark.parametrize("decisions", ["before", "after"])
def test_an_edit_inside_the_decisions_section_changes_authored_content(decisions):
    before = _ready_spec(_FOLLOWUPS, decisions)
    after = before.replace("`report.csv`", "`report.tsv`")
    assert before != after
    assert not same("spec", before, after)
    out = authored_content("spec", before)
    assert _DECISIONS.strip() in out
    assert "check the dashboard" not in out
