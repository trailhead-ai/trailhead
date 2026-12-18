"""The spec criteria parser the gates share (`covers_gate.parse_criteria`).

Fixtures are synthetic spec bodies under `tests/fixtures/` — never real vault
records. Each test feeds a body to the parser and checks which criterion
identifiers it finds, or that it refuses.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "plugins" / "craft" / "scripts"))

import covers_gate  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def _spec(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        pytest.param(
            "spec_ac1_to_ac9.md",
            [f"AC{n}" for n in range(1, 10)],
            id="grouping_subheading_and_nested_bullet_are_not_criteria",
        ),
        pytest.param(
            "spec_indented_heading_in_fence.md", ["AC1", "AC2"], id="indented_heading_in_fence_is_not_the_anchor"
        ),
        pytest.param("spec_heading_case_insensitive.md", ["AC1", "AC2"], id="lowercase_heading_is_the_anchor"),
        pytest.param(
            "spec_fenced_example_above_section.md", ["AC2"], id="fenced_example_above_section_contributes_nothing"
        ),
        pytest.param(
            "spec_fenced_criteria_inside_section.md",
            ["AC1", "AC2"],
            id="fenced_bullet_inside_section_is_not_a_criterion",
        ),
        pytest.param(
            "spec_forged_heading_via_line_separator.md", ["AC1"], id="heading_behind_line_separator_is_not_structure"
        ),
        pytest.param(
            "spec_forged_empty_section_via_line_separator.md",
            ["AC1", "AC2"],
            id="empty_heading_behind_paragraph_separator_is_not_the_anchor",
        ),
        pytest.param(
            "spec_html_comment_precedes_real_ac_heading.md",
            ["AC1", "AC2"],
            id="heading_in_comment_does_not_shadow_the_real_one",
        ),
        pytest.param("spec_unclosed_html_comment_masks_to_eof.md", ["AC1"], id="unclosed_comment_masks_to_end"),
        pytest.param(
            "spec_composed_comment_hides_duplicate_ac_heading.md",
            ["AC1", "AC2"],
            id="duplicate_heading_inside_a_comment_is_not_a_duplicate",
        ),
        pytest.param("spec_zero_criteria.md", [], id="heading_with_no_identifiers_yields_none"),
    ],
)
def test_parser_finds_exactly_the_visible_criteria(fixture, expected):
    assert covers_gate.parse_criteria(_spec(fixture)) == expected


@pytest.mark.parametrize("eol", ["\r\n", "\r"])
def test_commonmark_line_endings_parse_like_newlines(eol):
    body = _spec("spec_ac1_to_ac9.md")
    assert covers_gate.parse_criteria(body.replace("\n", eol)) == covers_gate.parse_criteria(body)


@pytest.mark.parametrize(
    "fixture",
    [
        pytest.param("spec_missing_ac_heading.md", id="inline_mention_is_not_a_heading"),
        pytest.param("spec_html_comment_hides_forged_ac_heading.md", id="heading_only_inside_a_comment"),
    ],
)
def test_a_body_with_no_visible_heading_is_refused(fixture):
    with pytest.raises(ValueError, match="no '## Acceptance Criteria' heading"):
        covers_gate.parse_criteria(_spec(fixture))


def test_a_second_visible_heading_is_refused_with_its_reason_code():
    with pytest.raises(covers_gate.DuplicateHeadingError) as caught:
        covers_gate.parse_criteria(_spec("spec_duplicate_ac_headings.md"))
    assert caught.value.reason_code == "duplicate-acceptance-criteria-heading"
