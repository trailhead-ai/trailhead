"""Tests for the candidate-set derivation gate.

The gate reads a spec body on stdin, derives its declared criteria via the
sibling `covers_gate.py`'s `parse_criteria`, derives what the spec's
`## Slices` ledger records as covered, and prints the candidate set (criteria
minus covered) plus whether the coverage union is complete enough to certify
loop termination.

Fixtures are synthetic spec bodies under `tests/fixtures/` — never real vault
records.

Exit-code contract:
  0 → derived cleanly, token block on stdout
  1 → integrity violation: a coverage token names an identifier the spec does
      not declare (`reason-code: undeclared-covered-identifier`)
  2 → fail-closed: empty/non-UTF-8 stdin, no `## Acceptance Criteria` heading,
      zero criterion identifiers (`reason-code: zero-criterion-identifiers`),
      or a malformed coverage token (`reason-code: malformed-coverage-token`)
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import random
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
SCRIPTS_DIR = REPO_ROOT / "plugins" / "craft" / "scripts"
GATE = SCRIPTS_DIR / "candidate_set.py"
FIXTURES = Path(__file__).parent / "fixtures"

sys.path.insert(0, str(SCRIPTS_DIR))
import candidate_set  # noqa: E402

TWO_LINES_TWO_COVERED = (FIXTURES / "spec_candidate_two_lines_two_covered.md").read_text(
    encoding="utf-8"
)
FULL_COVERAGE = (FIXTURES / "spec_candidate_full_coverage.md").read_text(encoding="utf-8")
FULL_COVERAGE_WITH_LEGACY_LINE = (
    FIXTURES / "spec_candidate_full_coverage_with_legacy_line.md"
).read_text(encoding="utf-8")
UNION_DISJOINT = (FIXTURES / "spec_candidate_union_disjoint.md").read_text(encoding="utf-8")
EMPTY_SLICES_SECTION = (FIXTURES / "spec_candidate_empty_slices_section.md").read_text(
    encoding="utf-8"
)
NO_SLICES_SECTION = (FIXTURES / "spec_candidate_no_slices_section.md").read_text(
    encoding="utf-8"
)
UNDECLARED_COVERAGE = (FIXTURES / "spec_candidate_undeclared_coverage.md").read_text(
    encoding="utf-8"
)
MALFORMED_TOKEN = (FIXTURES / "spec_candidate_malformed_token.md").read_text(encoding="utf-8")
DUPLICATE_TOKEN = (FIXTURES / "spec_candidate_duplicate_token.md").read_text(encoding="utf-8")
MISSING_HEADING_SPEC = (FIXTURES / "spec_missing_ac_heading.md").read_text(encoding="utf-8")
ZERO_CRITERIA_SPEC = (FIXTURES / "spec_zero_criteria.md").read_text(encoding="utf-8")
FORGED_FENCE = (FIXTURES / "spec_candidate_forged_slices_in_fence.md").read_text(
    encoding="utf-8"
)
FORGED_UNCLOSED_FENCE = (
    FIXTURES / "spec_candidate_forged_slices_unclosed_fence.md"
).read_text(encoding="utf-8")
FORGED_LINE_SEPARATOR = (
    FIXTURES / "spec_candidate_forged_slices_via_line_separator.md"
).read_text(encoding="utf-8")
INLINE_MENTION = (FIXTURES / "spec_candidate_inline_slices_mention.md").read_text(
    encoding="utf-8"
)
WRAPPED_ENTRIES = (FIXTURES / "spec_candidate_wrapped_ledger_entries.md").read_text(
    encoding="utf-8"
)
NONCANONICAL_BULLET_WITH_FULL_COVERAGE = (
    FIXTURES / "spec_candidate_noncanonical_bullet_with_full_coverage.md"
).read_text(encoding="utf-8")
NUMBERED_MARKER_BEFORE_ENTRY = (
    FIXTURES / "spec_candidate_numbered_marker_before_canonical_entry.md"
).read_text(encoding="utf-8")
NUMBERED_MARKER_AFTER_ENTRY = (
    FIXTURES / "spec_candidate_numbered_marker_after_canonical_entry.md"
).read_text(encoding="utf-8")
TRAILING_PROSE_LOSES_ENTRY_COVERAGE = (
    FIXTURES / "spec_candidate_trailing_prose_loses_entry_coverage.md"
).read_text(encoding="utf-8")
HTML_COMMENT_FORGES_COMPLETE_CERTIFICATION = (
    FIXTURES / "spec_candidate_html_comment_forges_complete_certification.md"
).read_text(encoding="utf-8")
DUPLICATE_SLICES_HEADING = (
    FIXTURES / "spec_candidate_duplicate_slices_heading.md"
).read_text(encoding="utf-8")
HTML_COMMENT_HIDES_DECOY_SLICES = (
    FIXTURES / "spec_candidate_html_comment_hides_decoy_slices.md"
).read_text(encoding="utf-8")
COMPOSED_COMMENT_HIDES_DUPLICATE_SLICES_HEADING = (
    FIXTURES / "spec_candidate_composed_comment_hides_duplicate_slices_heading.md"
).read_text(encoding="utf-8")
DUPLICATE_AC_AND_SLICES_HEADINGS = (
    FIXTURES / "spec_duplicate_ac_and_slices_headings.md"
).read_text(encoding="utf-8")
PARTIAL_ONLY = (FIXTURES / "spec_candidate_partial_only.md").read_text(encoding="utf-8")
FULL_AND_PARTIAL_SAME_ENTRY = (
    FIXTURES / "spec_candidate_full_and_partial_same_entry.md"
).read_text(encoding="utf-8")
MULTI_COVERS_WITH_PARTIAL = (
    FIXTURES / "spec_candidate_multi_covers_with_partial.md"
).read_text(encoding="utf-8")
PARTIAL_THEN_FULL = (FIXTURES / "spec_candidate_partial_then_full.md").read_text(
    encoding="utf-8"
)
FULL_THEN_PARTIAL = (FIXTURES / "spec_candidate_full_then_partial.md").read_text(
    encoding="utf-8"
)
LEGACY_WITH_MODERN_PARTIAL = (
    FIXTURES / "spec_candidate_legacy_with_modern_partial.md"
).read_text(encoding="utf-8")
UNDECLARED_PARTIAL_COVERAGE = (
    FIXTURES / "spec_candidate_undeclared_partial_coverage.md"
).read_text(encoding="utf-8")
MALFORMED_PARTIAL_TOKEN = (
    FIXTURES / "spec_candidate_malformed_partial_token.md"
).read_text(encoding="utf-8")
WRAPPED_LEDGER_PARTIAL = (
    FIXTURES / "spec_candidate_wrapped_ledger_partial.md"
).read_text(encoding="utf-8")
FORGED_PARTIAL_IN_FENCE = (
    FIXTURES / "spec_candidate_forged_partial_in_fence.md"
).read_text(encoding="utf-8")
FORGED_PARTIAL_IN_HTML_COMMENT = (
    FIXTURES / "spec_candidate_forged_partial_in_html_comment.md"
).read_text(encoding="utf-8")
TORN_APPEND_PARTIAL = (FIXTURES / "spec_candidate_torn_append_partial.md").read_text(
    encoding="utf-8"
)
LEDGER_ENTRIES_LOOSE_LIST = (
    FIXTURES / "spec_candidate_ledger_entries_loose_list_continuation.md"
).read_text(encoding="utf-8")

_UNDECLARED_REASON_CODE = "reason-code: undeclared-covered-identifier"
_MALFORMED_REASON_CODE = "reason-code: malformed-coverage-token"
_ZERO_CRITERIA_REASON_CODE = "reason-code: zero-criterion-identifiers"


def _run(spec_body: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GATE)],
        input=spec_body,
        capture_output=True,
        text=True,
        cwd=str(cwd) if cwd is not None else None,
    )


def _tokens(stdout: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip()
    return out


# ---- 1. two ledger lines, two identifiers covered -------------------------


def test_two_ledger_lines_yield_remaining_seven_candidates():
    r = _run(TWO_LINES_TWO_COVERED)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "AC3, AC4, AC5, AC6, AC7, AC8, AC9"
    assert tokens["complete-eligible"] == "yes"


# ---- 2. full coverage terminates the loop ----------------------------------


def test_full_coverage_yields_no_candidates_and_eligible():
    r = _run(FULL_COVERAGE)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "none"
    assert tokens["complete-eligible"] == "yes"


# ---- 3. full coverage but one legacy line blocks the eligibility claim ----


def test_full_coverage_with_one_legacy_line_is_not_eligible():
    r = _run(FULL_COVERAGE_WITH_LEGACY_LINE)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "none"
    assert tokens["complete-eligible"] == "no"


# ---- 4. coverage is a union across lines, not latest-wins ------------------


def _union_covered_via_accessor(spec_body: str) -> set[str]:
    """The same full-wins-over-partial union `parse_ledger` derives
    internally, re-derived here from `parse_ledger_entries`'s per-entry
    structure — so this extension pins the union through Task 1's new
    accessor too, not only through the frozen `parse_ledger` return."""
    entries = candidate_set.parse_ledger_entries(spec_body)
    covered: dict[str, None] = {}
    for entry in entries:
        covered.update(dict.fromkeys(entry.covers))
    return set(covered)


def test_coverage_is_the_union_across_disjoint_ledger_lines():
    r = _run(UNION_DISJOINT)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC1, AC3, AC2, AC4" or set(
        tokens["covered"].split(", ")
    ) == {"AC1", "AC2", "AC3", "AC4"}
    assert set(tokens["candidates"].split(", ")) == {"AC5", "AC6", "AC7", "AC8", "AC9"}
    assert tokens["complete-eligible"] == "yes"

    # The same union, re-derived through parse_ledger_entries: the accessor
    # this refactor introduces must agree with parse_ledger's own answer.
    assert _union_covered_via_accessor(UNION_DISJOINT) == {"AC1", "AC2", "AC3", "AC4"}
    # Order-independence through the accessor too: reversing entry order must
    # not change the union.
    reversed_entries = list(reversed(candidate_set.parse_ledger_entries(UNION_DISJOINT)))
    reversed_covered: dict[str, None] = {}
    for entry in reversed_entries:
        reversed_covered.update(dict.fromkeys(entry.covers))
    assert set(reversed_covered) == {"AC1", "AC2", "AC3", "AC4"}

    # Full winning over partial, independent of entry order, read through the
    # accessor rather than the gate's own merged output.
    partial_then_full_entries = candidate_set.parse_ledger_entries(PARTIAL_THEN_FULL)
    full_then_partial_entries = candidate_set.parse_ledger_entries(FULL_THEN_PARTIAL)
    for entries in (partial_then_full_entries, full_then_partial_entries):
        covered: dict[str, None] = {}
        partial: dict[str, None] = {}
        for entry in entries:
            covered.update(dict.fromkeys(entry.covers))
            partial.update(dict.fromkeys(entry.partial))
        # Full coverage wins over partial for the same identifier: it is
        # never left in `partial` once any entry has fully covered it.
        assert "AC2" in covered
        final_partial = {i for i in partial if i not in covered}
        assert "AC2" not in final_partial


# ---- 5. no ledger at all, or an empty one, still yields every criterion ----


def test_empty_slices_section_yields_every_criterion_as_candidate():
    r = _run(EMPTY_SLICES_SECTION)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9"
    assert tokens["complete-eligible"] == "yes"


def test_no_slices_section_yields_every_criterion_as_candidate():
    r = _run(NO_SLICES_SECTION)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9"
    assert tokens["complete-eligible"] == "yes"


# ---- 6. undeclared coverage identifier is an integrity violation ----------


def test_undeclared_coverage_identifier_exits_1_with_reason_code():
    r = _run(UNDECLARED_COVERAGE)
    assert r.returncode == 1, r.stderr + r.stdout
    assert _UNDECLARED_REASON_CODE in r.stderr, r.stderr
    assert "AC99" in r.stderr


# ---- 7. malformed coverage token fails closed ------------------------------


def test_malformed_coverage_token_exits_2_with_reason_code():
    r = _run(MALFORMED_TOKEN)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _MALFORMED_REASON_CODE in r.stderr, r.stderr


def test_malformed_coverage_token_remedy_names_the_token_not_a_nonexistent_flag():
    """This gate has no `--covers` flag, so its stderr must never point an
    operator at one — even though the underlying validation is reused from
    `covers_gate.py`, whose own message does name that flag correctly for its
    own CLI."""
    r = _run(MALFORMED_TOKEN)
    assert r.returncode == 2, r.stderr + r.stdout
    assert "--covers" not in r.stderr, r.stderr
    assert "ledger coverage token" in r.stderr, r.stderr


def test_within_entry_duplicate_coverage_identifier_is_malformed():
    r = _run(DUPLICATE_TOKEN)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _MALFORMED_REASON_CODE in r.stderr, r.stderr


# ---- 8. no heading / zero identifiers fail closed --------------------------


def test_missing_acceptance_criteria_heading_exits_2():
    r = _run(MISSING_HEADING_SPEC)
    assert r.returncode == 2, r.stderr + r.stdout


def test_zero_criterion_identifiers_exits_2_with_reason_code():
    r = _run(ZERO_CRITERIA_SPEC)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _ZERO_CRITERIA_REASON_CODE in r.stderr, r.stderr


# ---- 9. empty stdin fails closed -------------------------------------------


def test_empty_stdin_exits_2():
    r = _run("")
    assert r.returncode == 2, r.stderr + r.stdout


# ---- 10. forged-structure class: mandatory, not optional -------------------


def test_forged_slices_ledger_inside_fenced_block_is_invisible():
    """The fake `## Slices` heading and fully-covering line sit inside a
    fenced worked example; the real (empty) ledger below it must be what the
    gate reads, so the fenced forgery must not produce `candidates: none`."""
    r = _run(FORGED_FENCE)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] != "none"
    assert tokens["candidates"] == "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9"


def test_forged_slices_ledger_behind_unclosed_fence_is_invisible():
    """The fence inside `## Slices` opens and never closes, so masking must
    extend to the end of the document. A masker that stops at EOF without
    keeping the fence open would let the forged full-coverage entry inside
    it be read as a real ledger entry — the mutation this pins against is
    disabling fenced-block masking entirely (`fenced = [False] * len(lines)`),
    which turns this fixture's `candidates: AC1..AC9` into a false
    `candidates: none, complete-eligible: yes`."""
    r = _run(FORGED_UNCLOSED_FENCE)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] != "none"
    assert tokens["candidates"] == "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9"
    assert tokens["complete-eligible"] == "yes"


def test_forged_slices_ledger_behind_line_separator_is_invisible():
    """The fake heading and line are hidden behind U+2028 inside one ordinary
    prose paragraph, not a real CommonMark line break. A parser that treats
    U+2028 as a line break would anchor on the fake heading and wrongly
    report the spec fully covered."""
    r = _run(FORGED_LINE_SEPARATOR)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] != "none"
    assert tokens["candidates"] == "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9"


def test_inline_mid_sentence_slices_mention_does_not_anchor():
    """`## Slices` mentioned inline, mid-sentence, is not a heading match at
    line start, so the fake ledger line that follows it must not be read as
    coverage — only the real, empty `## Slices` section at the end counts."""
    r = _run(INLINE_MENTION)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9"
    assert tokens["complete-eligible"] == "yes"


# ---- 11a. logical entries, not physical lines: the real vault ledger shape -------


def test_wrapped_ledger_entries_are_scored_as_logical_entries():
    """Mirrors the real vault ledger shape: each entry wraps its value-claim prose
    across several physical lines, with the trailing parenthetical on its own
    continuation line. Scoring physical lines instead of logical entries loses
    every wrapped entry's coverage entirely — the defect this pins against."""
    r = _run(WRAPPED_ENTRIES)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert set(tokens["covered"].split(", ")) == {"AC1", "AC2", "AC5", "AC7"}, tokens
    assert tokens["candidates"] == "AC3, AC4, AC6, AC8, AC9"
    assert tokens["complete-eligible"] == "yes"


# ---- 11b. a non-canonical bullet marker forces ineligibility, fail-closed --------


def test_noncanonical_bullet_marker_forces_ineligible_despite_full_literal_coverage():
    """A ledger entry marked with the wrong bullet character is invisible to the
    canonical bullet regex. The eligibility rule must still catch it rather than
    silently reporting the coverage union complete."""
    r = _run(NONCANONICAL_BULLET_WITH_FULL_COVERAGE)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "none"
    assert tokens["complete-eligible"] == "no"


# ---- 11b2. a numbered-marker line forces ineligibility regardless of position ----


def test_numbered_marker_before_canonical_entry_forces_ineligible():
    """A numbered-list-marked line sitting BEFORE the section's only canonical
    entry must still force ineligibility — the eligibility rule must not be
    fooled by position, only by whether the section holds a canonical entry
    or attempted-entry content that isn't one."""
    r = _run(NUMBERED_MARKER_BEFORE_ENTRY)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "none", (
        "the canonical entry still covers every criterion literally: " f"{tokens}"
    )
    assert tokens["complete-eligible"] == "no", (
        "a numbered-marker line before the canonical entry must still block "
        f"eligibility, the same as one placed after it: {tokens}"
    )


def test_numbered_marker_after_canonical_entry_forces_ineligible():
    """The same numbered-marker content, placed AFTER the canonical entry —
    pins the mirror direction with a numbered marker specifically, since the
    existing after-position fixture uses an asterisk bullet instead."""
    r = _run(NUMBERED_MARKER_AFTER_ENTRY)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["candidates"] == "none"
    assert tokens["complete-eligible"] == "no"


# ---- 11b3. unmarked trailing prose swallows the preceding entry, fail-closed ----


def test_trailing_prose_after_an_entry_loses_its_coverage_but_stays_fail_closed():
    """Unmarked prose between two entries (an operator note, a sub-heading) is
    read as an ordinary continuation line of the entry above it — this is the
    same mechanism that lets a wrapped value claim's trailing parenthetical
    land on its own continuation line, so it cannot be special-cased away
    without breaking that. The affected entry's own coverage is dropped
    entirely, but the union is reported ineligible rather than fabricated
    complete: the second entry's coverage is still recognized, and eligible
    is false because the first entry no longer parses."""
    r = _run(TRAILING_PROSE_LOSES_ENTRY_COVERAGE)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC3, AC4", (
        "the first entry's AC1, AC2 coverage must be lost once trailing "
        f"prose pushes its parenthetical off the end of the entry text: {tokens}"
    )
    assert tokens["complete-eligible"] == "no"


# ---- 11c. non-UTF-8 stdin fails closed -------------------------------------


def test_non_utf8_stdin_exits_2():
    """The invalid byte sits inside an otherwise well-formed spec body (a real
    `## Acceptance Criteria` heading with declared criteria), so the only way
    this can fail closed is the UTF-8 decode itself — a body that fails for
    the missing-heading reason instead would pass this test for the wrong
    reason."""
    body = FULL_COVERAGE.encode("utf-8")
    mutated = body.replace(b"AC1", b"AC1\xff\xfe", 1)
    r = subprocess.run(
        [sys.executable, str(GATE)],
        input=mutated,
        capture_output=True,
    )
    stderr = r.stderr.decode(errors="replace")
    assert r.returncode == 2, stderr + r.stdout.decode(errors="replace")
    assert "not valid UTF-8" in stderr, stderr


# ---- 11. sibling import resolves regardless of the caller's cwd -----------


def test_sibling_import_resolves_from_an_unrelated_cwd(tmp_path):
    r = _run(FULL_COVERAGE, cwd=tmp_path)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "ModuleNotFoundError" not in r.stderr


# ---- 13. a symlinked entry point stays sibling-import-safe -----------------


def test_symlinked_entry_point_still_resolves_the_sibling_import(tmp_path):
    link = tmp_path / "candidate_set_link.py"
    link.symlink_to(GATE)
    r = subprocess.run(
        [sys.executable, str(link)],
        input=FULL_COVERAGE,
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert "ModuleNotFoundError" not in r.stderr


# ---- 14. HTML comment blindness: a payload hidden in a comment must never
# forge a complete-eligible certification --------------------------------


def test_html_comment_forged_structure_never_certifies_complete_eligible():
    """The fixture's only `## Acceptance Criteria` heading, its only
    criterion, and its only `## Slices` entry live inside an HTML comment —
    invisible in every rendered view. A comment-blind gate anchors on the
    forged heading and reports a fabricated `complete-eligible: yes`. The
    gate must fail closed with no real heading found."""
    r = _run(HTML_COMMENT_FORGES_COMPLETE_CERTIFICATION)
    assert r.returncode == 2, r.stderr + r.stdout


def test_html_comment_hides_decoy_slices_entry_without_shadowing_the_real_one():
    """A decoy `## Slices` section — claiming full coverage — lives inside a
    comment above the real section. The masked decoy must contribute no
    coverage and must not be picked as the anchor; only the real entry's
    coverage counts."""
    r = _run(HTML_COMMENT_HIDES_DECOY_SLICES)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC1", tokens
    assert tokens["candidates"] == "AC2", tokens
    assert tokens["complete-eligible"] == "yes", tokens


# ---- 15. heading uniqueness: a second unmasked heading is fail-closed -----


def test_duplicate_unmasked_slices_heading_fails_closed_with_its_own_reason_code():
    """A visible second `## Slices` heading silently replaces the real
    ledger for a first-match-wins scanner — the benign-direction variant,
    where a duplicate section drops a real ledger entry rather than forging
    one. The gate must detect it and fail closed."""
    r = _run(DUPLICATE_SLICES_HEADING)
    assert r.returncode == 2, r.stderr + r.stdout
    assert "reason-code: duplicate-slices-heading" in r.stderr, r.stderr


def test_duplicate_ac_heading_fails_closed_before_reaching_the_ledger():
    """A spec with both a duplicate `## Acceptance Criteria` heading and a
    duplicate `## Slices` heading must fail closed on the criteria parse
    (shared with `covers_gate.py`) — this is the exact repro chaining both
    findings into one document."""
    r = _run(DUPLICATE_AC_AND_SLICES_HEADINGS)
    assert r.returncode == 2, r.stderr + r.stdout
    assert "reason-code: duplicate-acceptance-criteria-heading" in r.stderr, r.stderr


def test_composed_html_comment_hides_its_own_internal_duplicate_slices_heading():
    """The two findings chained: an HTML comment hides a decoy section that
    itself contains a duplicate `## Slices` heading. Both decoy occurrences
    are masked, so the single real `## Slices` section outside the comment
    remains unique — the gate must derive normally, not report a false
    duplicate and not count either decoy's coverage."""
    r = _run(COMPOSED_COMMENT_HIDES_DUPLICATE_SLICES_HEADING)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC1", tokens
    assert tokens["candidates"] == "AC2", tokens
    assert tokens["complete-eligible"] == "yes", tokens


# ---- 16. partial coverage: a criterion covered only partially stays a candidate --


def test_partial_only_entry_reports_partial_and_keeps_the_criterion_a_candidate():
    """An entry carrying only `partially covers AC2` puts AC2 on the `partial:`
    line and leaves it in `candidates:` — this is AC6, the criterion the whole
    slice exists for."""
    r = _run(PARTIAL_ONLY)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["partial"] == "AC2", tokens
    assert "AC2" in tokens["candidates"].split(", "), tokens
    assert tokens["covered"] == "none", tokens


def test_partial_only_entry_alone_is_modern_and_stays_eligible():
    """A single entry carrying only a partial field is a modern entry for
    eligibility purposes — it alone does not force `complete-eligible: no`."""
    r = _run(PARTIAL_ONLY)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["complete-eligible"] == "yes", tokens


def test_entry_with_both_covers_and_partial_covers_reports_both_correctly():
    """An entry carrying `covers AC5, partially covers AC2` reports AC5 covered,
    AC2 partial, and AC2 still a candidate."""
    r = _run(FULL_AND_PARTIAL_SAME_ENTRY)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC5", tokens
    assert tokens["partial"] == "AC2", tokens
    assert "AC2" in tokens["candidates"].split(", "), tokens
    assert "AC5" not in tokens["candidates"].split(", "), tokens


def test_multi_identifier_covers_list_alongside_a_partial_field_splits_correctly():
    """An entry carrying `covers AC1, AC2, partially covers AC3` — a
    multi-identifier `covers` list, comma-separated, immediately followed by
    the `partially covers` field — must still split the partial field off
    before the greedy `covers` group is applied to what remains. Every
    active fixture up to now paired a comma-free `covers` value with a
    partial field; this is the shape that would break if the split ran
    the other way around, since a greedy `covers` pattern would otherwise
    swallow the trailing `partially covers` field as part of its own
    comma-separated list."""
    r = _run(MULTI_COVERS_WITH_PARTIAL)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC1, AC2", tokens
    assert tokens["partial"] == "AC3", tokens
    candidates = tokens["candidates"].split(", ")
    assert "AC3" in candidates, tokens
    assert "AC1" not in candidates and "AC2" not in candidates, tokens


def test_partial_then_full_over_the_same_identifier_reports_it_fully_covered():
    """Two entries, one partial and a later one full over the same identifier,
    report it fully covered and absent from both `partial:` and `candidates:`."""
    r = _run(PARTIAL_THEN_FULL)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC2", tokens
    assert tokens["partial"] == "none", tokens
    assert "AC2" not in tokens["candidates"].split(", "), tokens


def test_full_then_partial_over_the_same_identifier_produces_the_identical_result():
    """The same pair in the OPPOSITE ledger order produces the identical
    result — full wins independent of order, per the union invariant."""
    r = _run(FULL_THEN_PARTIAL)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC2", tokens
    assert tokens["partial"] == "none", tokens
    assert "AC2" not in tokens["candidates"].split(", "), tokens


def test_legacy_entry_alongside_a_modern_partial_entry_still_forces_ineligible():
    """A ledger with a legacy entry (neither field) still reports
    `complete-eligible: no`, even alongside a modern partial-only entry."""
    r = _run(LEGACY_WITH_MODERN_PARTIAL)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["complete-eligible"] == "no", tokens


def test_partial_prints_none_when_no_entry_carries_the_field():
    """`partial:` prints `none` when no entry carries the field."""
    r = _run(TWO_LINES_TWO_COVERED)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["partial"] == "none", tokens


def test_partial_token_naming_undeclared_identifier_exits_1():
    """A partial token naming an undeclared identifier exits 1 with
    `reason-code: undeclared-covered-identifier`, matching the full-coverage
    path."""
    r = _run(UNDECLARED_PARTIAL_COVERAGE)
    assert r.returncode == 1, r.stderr + r.stdout
    assert _UNDECLARED_REASON_CODE in r.stderr, r.stderr
    assert "AC99" in r.stderr


def test_malformed_partial_token_exits_2():
    """A malformed partial token exits 2 with `reason-code:
    malformed-coverage-token`."""
    r = _run(MALFORMED_PARTIAL_TOKEN)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _MALFORMED_REASON_CODE in r.stderr, r.stderr


def test_malformed_partial_token_remedy_names_the_token_not_a_nonexistent_flag():
    """Same remedy-naming contract as the full-coverage malformed token
    above, but for the `partially covers` field: the message must name the
    ledger coverage token, never `--partial-covers` — a flag this gate
    accepts under neither name."""
    r = _run(MALFORMED_PARTIAL_TOKEN)
    assert r.returncode == 2, r.stderr + r.stdout
    assert "--partial-covers" not in r.stderr, r.stderr
    assert "ledger coverage token" in r.stderr, r.stderr


def test_wrapped_ledger_entries_with_partial_fields_are_scored_as_logical_entries():
    """Fixture the WRAPPED ledger shape, not only the tidy single-line one — a
    partial-coverage fixture that wraps its value claim across several
    physical lines, with the trailing parenthetical on a continuation line."""
    r = _run(WRAPPED_LEDGER_PARTIAL)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC5", tokens
    assert set(tokens["partial"].split(", ")) == {"AC2", "AC7"}, tokens
    assert tokens["complete-eligible"] == "yes", tokens


def test_forged_partial_token_inside_fenced_block_contributes_nothing():
    """A partial token inside a fenced code block contributes nothing — only
    the real ledger entry outside it counts."""
    r = _run(FORGED_PARTIAL_IN_FENCE)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["partial"] == "AC2", tokens
    assert tokens["covered"] == "none", tokens
    assert tokens["candidates"] == "AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9", tokens


def test_forged_partial_token_inside_html_comment_contributes_nothing():
    """A partial token inside an HTML comment contributes nothing — only the
    real ledger entry outside the comment counts."""
    r = _run(FORGED_PARTIAL_IN_HTML_COMMENT)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["partial"] == "AC1", tokens
    assert tokens["covered"] == "none", tokens
    assert tokens["candidates"] == "AC1, AC2", tokens


def test_torn_append_over_a_partial_entry_under_reports_rather_than_fabricates():
    """A ledger whose entries interleave as a concurrent double-append would —
    a partial-covering entry torn by an unmarked interleaved line — still
    fails closed under the dual-field shape: it under-reports coverage rather
    than fabricating it. The torn entry's own partial coverage is lost, but
    the second entry's full coverage still counts."""
    r = _run(TORN_APPEND_PARTIAL)
    assert r.returncode == 0, r.stderr + r.stdout
    tokens = _tokens(r.stdout)
    assert tokens["covered"] == "AC3", tokens
    assert tokens["partial"] == "none", tokens
    assert "AC2" in tokens["candidates"].split(", "), tokens
    assert tokens["complete-eligible"] == "no", tokens


# ---- 17. parse_ledger_entries: the per-entry sibling accessor --------------
#
# `parse_ledger_entries` is a new Python API, not a CLI flag, so these tests
# call it directly rather than through `_run`'s subprocess — matching how
# `test_criterion_gate.py` calls `criterion_gate` directly for the same
# reason.


def test_parse_ledger_entries_count_matches_canonical_bullets():
    """Contract item 1: one entry per canonical ledger bullet, the entry
    count matching the number of canonical bullets in the section."""
    entries = candidate_set.parse_ledger_entries(TWO_LINES_TWO_COVERED)
    assert len(entries) == 2, entries
    assert [e.task_id for e in entries] == ["first", "second"], entries

    entries = candidate_set.parse_ledger_entries(FULL_COVERAGE)
    assert len(entries) == 2, entries


def test_parse_ledger_entries_reports_tokens_per_entry_not_merged_across_section():
    """Contract item 2: two entries carrying different covers tokens are
    distinguishable in the return — precisely what `parse_ledger`'s merged
    triple cannot express."""
    entries = candidate_set.parse_ledger_entries(UNION_DISJOINT)
    assert len(entries) == 2, entries
    assert entries[0].task_id == "first"
    assert entries[0].covers == ["AC1", "AC3"], entries[0]
    assert entries[0].partial == [], entries[0]
    assert entries[1].task_id == "second"
    assert entries[1].covers == ["AC2", "AC4"], entries[1]
    assert entries[1].partial == [], entries[1]


def test_parse_ledger_entries_surfaces_a_torn_interleaved_pair_as_two_entries():
    """Contract item 3: a concurrent double-append that tears one entry's
    parenthetical off and interleaves unmarked prose between two canonical
    bullets — the shape `parse_ledger`'s own docstring discloses merges into
    one broken entry — must surface here as two distinct, correctly-parsed
    entries instead."""
    entries = candidate_set.parse_ledger_entries(TORN_APPEND_PARTIAL)
    assert len(entries) == 2, entries
    assert entries[0].task_id == "first"
    assert entries[0].covers == [], entries[0]
    assert entries[0].partial == ["AC2"], entries[0]
    assert entries[1].task_id == "second"
    assert entries[1].covers == ["AC3"], entries[1]
    assert entries[1].partial == [], entries[1]


def test_parse_ledger_entries_frozen_parse_ledger_unchanged_on_the_same_fixture():
    """Contract item 4: `parse_ledger`'s three return values are unchanged —
    asserted as a relationship against the same fixture `parse_ledger_entries`
    reads two entries from, not by re-reading the implementation. The merge
    that drops the torn entry's own coverage is exactly what `parse_ledger`
    must still do, even though `parse_ledger_entries` sees two entries here."""
    criteria = [f"AC{n}" for n in range(1, 10)]
    covered, partial, eligible = candidate_set.parse_ledger(TORN_APPEND_PARTIAL, criteria)
    assert covered == ["AC3"], (covered, partial, eligible)
    assert partial == [], (covered, partial, eligible)
    assert eligible is False, (covered, partial, eligible)


_NONCANONICAL_ONLY_SLICES_SECTION = (
    "# Fixture: a Slices section with only a non-canonical marker line\n\n"
    "## Acceptance Criteria\n\n- **AC1.** A fixture criterion.\n\n## Slices\n\n"
    "* **Only entry** — marked with the wrong bullet character. "
    "(`task/only`, closed 2026-01-01, covers AC1)\n"
)


def test_parse_ledger_entries_empty_slices_section_yields_empty_list_without_raising():
    """Contract item 5: an absent, empty, or non-canonical-only `## Slices`
    section yields an empty entry list without raising."""
    assert candidate_set.parse_ledger_entries(NO_SLICES_SECTION) == []
    assert candidate_set.parse_ledger_entries(EMPTY_SLICES_SECTION) == []
    # A section with ONLY non-canonical marker content (no canonical bullet
    # at all) yields no entries — distinct from the mixed fixture below,
    # which does carry a real canonical entry alongside the marker line.
    assert candidate_set.parse_ledger_entries(_NONCANONICAL_ONLY_SLICES_SECTION) == []
    assert candidate_set.parse_ledger_entries(NUMBERED_MARKER_BEFORE_ENTRY) != []


def test_parse_ledger_entries_loose_list_continuation_folds_across_a_blank_line():
    """Contract item 6 (loose-list half): a blank line inside a list item
    does not end the entry — an indented continuation reached across a
    blank line still folds into the same entry, matching `parse_ledger`'s
    own join on the identical fixture."""
    entries = candidate_set.parse_ledger_entries(LEDGER_ENTRIES_LOOSE_LIST)
    assert len(entries) == 2, entries
    assert entries[0].task_id == "first"
    assert entries[0].covers == ["AC1", "AC2"], entries[0]
    assert entries[1].task_id == "second"
    assert entries[1].covers == ["AC3"], entries[1]


def test_parse_ledger_entries_masked_region_content_is_invisible_to_the_walk():
    """Contract item 6 (masking half): content inside a fenced block or an
    HTML comment is invisible to the walk, exactly as it is to
    `parse_ledger`'s. `FORGED_FENCE`'s only ledger content lives inside a
    fenced worked example, so a masking-blind walk would report one entry
    instead of zero."""
    assert candidate_set.parse_ledger_entries(FORGED_FENCE) == []

    entries = candidate_set.parse_ledger_entries(HTML_COMMENT_HIDES_DECOY_SLICES)
    assert len(entries) == 1, entries
    assert entries[0].task_id == "real", entries[0]
    assert entries[0].covers == ["AC1"], entries[0]


def test_parse_ledger_entries_start_and_end_line_span_the_entry():
    """The line span an accessor consumer would use to name the offending
    source line: 1-indexed, inclusive, and matching the entry's actual
    physical extent in the fixture body."""
    lines = TWO_LINES_TWO_COVERED.splitlines()
    first_bullet_line = next(
        i for i, line in enumerate(lines, start=1) if line.startswith("- **First slice**")
    )
    second_bullet_line = next(
        i for i, line in enumerate(lines, start=1) if line.startswith("- **Second slice**")
    )

    entries = candidate_set.parse_ledger_entries(TWO_LINES_TWO_COVERED)
    assert entries[0].start_line == first_bullet_line == entries[0].end_line, entries[0]
    assert entries[1].start_line == second_bullet_line == entries[1].end_line, entries[1]

    wrapped = candidate_set.parse_ledger_entries(WRAPPED_ENTRIES)
    lines = WRAPPED_ENTRIES.splitlines()
    first_start = next(
        i for i, line in enumerate(lines, start=1) if line.startswith("- **First slice**")
    )
    first_end = next(
        i for i, line in enumerate(lines, start=1) if "task/first" in line
    )
    assert wrapped[0].start_line == first_start, wrapped[0]
    assert wrapped[0].end_line == first_end, wrapped[0]


# ---------------------------------------------------------------------------
# Security finding 2 — `_select_structured_span`'s blank-line lookahead was
# O(n^2): a bullet followed by a long blank run ending in an indented
# continuation rescanned the whole remaining blank run from a fresh inner
# loop at every outer `k`. Fixed to compute each blank run's boundary once
# and reuse it across the whole run.
#
# `parse_ledger`'s `(covered, partial, eligible)` return is frozen and does
# not call `_select_structured_span` at all (it joins every block line
# unconditionally via `_iter_ledger_entries`), so it is included below only
# as a sanity check; `parse_ledger_entries`'s `LedgerEntry` shape and
# `find_unclaimed_ledger_lines`'s results are the two accessors that
# actually exercise the changed code path, and are the ones this must prove
# pure-performance, zero-behavior-change over.
# ---------------------------------------------------------------------------

# A full copy of `candidate_set.py` carrying `_select_structured_span`'s
# quadratic blank-run lookahead, vendored as a fixture so the differential
# comparison below (`_differential_compare`) has a reference implementation
# to run every corpus body through alongside the module under test.
_BASELINE_CANDIDATE_SET_PATH = FIXTURES / "candidate_set_pre_linear_fix_baseline.py"


def _load_module_from_path(path: Path, name: str):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


_OLD_CANDIDATE_SET = _load_module_from_path(_BASELINE_CANDIDATE_SET_PATH, "candidate_set_baseline")


def _make_blank_run_body(n_blanks: int) -> str:
    return (
        "## Acceptance Criteria\n\n- **AC1.** A fixture criterion.\n\n"
        "## Slices\n\n"
        "- **First slice** — a fixture value claim with a long blank run.\n"
        + ("\n" * n_blanks)
        + "  (`task/alpha`, closed 2026-01-01, covers AC1)\n"
    )


def _fuzz_ledger_bodies(seed: int, count: int) -> list[str]:
    """Deterministic fuzz corpus covering blank runs, loose-list
    continuations, masked regions (fenced/HTML-comment), non-canonical
    markers, and torn/interleaved appends — the shapes
    `_select_structured_span` and its two callers must stay behaviorally
    identical over."""
    rng = random.Random(seed)
    kinds = (
        "canonical",
        "canonical_wrapped",
        "canonical_blank_run",
        "noncanonical_star",
        "noncanonical_numbered",
        "noncanonical_indented",
        "fenced",
        "html_comment",
        "torn",
    )
    bodies = []
    for i in range(count):
        n_entries = rng.randint(1, 4)
        lines = ["## Acceptance Criteria", "", "- **AC1.** A fixture criterion.", "", "## Slices", ""]
        for j in range(n_entries):
            task_id = f"task{i}-{j}"
            date = f"2026-01-0{(j % 9) + 1}"
            kind = rng.choice(kinds)
            if kind == "canonical":
                lines.append(
                    f"- **Slice {j}** — a value claim. (`task/{task_id}`, closed {date}, covers AC1)"
                )
            elif kind == "canonical_wrapped":
                lines.append(f"- **Slice {j}** — a value claim that wraps")
                lines.append(f"  across a line. (`task/{task_id}`, closed {date}, covers AC1)")
            elif kind == "canonical_blank_run":
                n_blanks = rng.randint(0, 6)
                lines.append(f"- **Slice {j}** — a value claim with a blank run.")
                lines.extend([""] * n_blanks)
                lines.append(f"  (`task/{task_id}`, closed {date}, covers AC1)")
            elif kind == "noncanonical_star":
                lines.append(
                    f"* **Slice {j}** — wrong bullet marker. (`task/{task_id}`, closed {date}, covers AC1)"
                )
            elif kind == "noncanonical_numbered":
                lines.append(
                    f"{j + 1}. **Slice {j}** — numbered marker. (`task/{task_id}`, closed {date}, covers AC1)"
                )
            elif kind == "noncanonical_indented":
                lines.append(
                    f"  - **Slice {j}** — indented marker. (`task/{task_id}`, closed {date}, covers AC1)"
                )
            elif kind == "fenced":
                lines.append("```")
                lines.append(
                    f"- **Fake** — inside a fence. (`task/{task_id}`, closed {date}, covers AC1)"
                )
                lines.append("```")
            elif kind == "html_comment":
                lines.append(
                    f"<!-- - **Fake** — inside a comment. (`task/{task_id}`, closed {date}, covers AC1) -->"
                )
            elif kind == "torn":
                lines.append(f"- **Slice {j}a** — a value claim torn by a concurrent append")
                lines.append("some unmarked interleaved prose with no marker of its own")
                lines.append(
                    f"- **Slice {j}b** — the second half. (`task/{task_id}`, closed {date}, covers AC1)"
                )
        bodies.append("\n".join(lines) + "\n")
    return bodies


def _real_slices_fixture_bodies() -> list[str]:
    bodies = []
    for path in sorted(FIXTURES.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if "## Slices" in text:
            bodies.append(text)
    return bodies


def _safe_call(module, fn_name: str, *args):
    try:
        return ("ok", getattr(module, fn_name)(*args))
    except Exception as e:  # noqa: BLE001 - comparing exception shape across both modules
        return ("err", type(e).__name__, str(e))


def _differential_compare(body: str) -> tuple[list[str], int]:
    """Return (names of any accessor whose old-vs-new result diverges on
    `body`, number of accessor comparisons actually performed). Empty
    divergence list means the two modules agree completely on this body."""
    divergences = []
    comparisons = 0

    try:
        criteria = candidate_set.parse_criteria(body)
    except Exception:
        criteria = None

    if criteria is not None:
        old_ledger = _safe_call(_OLD_CANDIDATE_SET, "parse_ledger", body, criteria)
        new_ledger = _safe_call(candidate_set, "parse_ledger", body, criteria)
        comparisons += 1
        if old_ledger != new_ledger:
            divergences.append("parse_ledger")

    old_entries = _safe_call(_OLD_CANDIDATE_SET, "parse_ledger_entries", body)
    new_entries = _safe_call(candidate_set, "parse_ledger_entries", body)
    comparisons += 1
    if old_entries != new_entries:
        divergences.append("parse_ledger_entries")

    old_unclaimed = _safe_call(_OLD_CANDIDATE_SET, "find_unclaimed_ledger_lines", body)
    new_unclaimed = _safe_call(candidate_set, "find_unclaimed_ledger_lines", body)
    comparisons += 1
    if old_unclaimed != new_unclaimed:
        divergences.append("find_unclaimed_ledger_lines")

    return divergences, comparisons


def test_select_structured_span_fix_is_behaviorally_identical_to_the_baseline():
    """Pure-performance proof, measured rather than asserted: every real
    fixture spec body carrying a `## Slices` section, plus a 2,000-case fuzz
    corpus covering blank runs, loose-list continuations, masked regions,
    non-canonical markers, and torn appends, run through both the pre-fix
    (quadratic) and post-fix (linear) implementations of
    `_select_structured_span`'s two callers — zero divergence required."""
    real_bodies = _real_slices_fixture_bodies()
    fuzz_bodies = _fuzz_ledger_bodies(seed=20260904, count=2000)
    corpus = real_bodies + fuzz_bodies

    divergences: list[tuple[str, str]] = []
    comparisons = 0
    for body in corpus:
        body_divergences, body_comparisons = _differential_compare(body)
        comparisons += body_comparisons
        for accessor in body_divergences:
            divergences.append((accessor, body[:80]))

    assert not divergences, (
        f"{len(divergences)} divergence(s) out of {comparisons} comparisons across "
        f"{len(corpus)} bodies ({len(real_bodies)} real, {len(fuzz_bodies)} fuzz): "
        f"{divergences[:5]}"
    )
    print(
        f"differential: {comparisons} comparisons across {len(corpus)} bodies "
        f"({len(real_bodies)} real fixtures, {len(fuzz_bodies)} fuzz cases), "
        f"{len(divergences)} divergences"
    )


def test_select_structured_span_blank_run_lookahead_is_linear_not_quadratic():
    """Bounded-time pin that would fail under the pre-fix quadratic
    implementation: measured pre-fix, 8,000 blank lines between a bullet and
    its indented continuation took ~0.75s, scaling as n^2 (4x per doubling) —
    20,000 blanks would take ~4.7s under that curve. The linear fix
    completes well inside the 2s bound."""
    body = _make_blank_run_body(20_000)
    start = time.perf_counter()
    entries = candidate_set.parse_ledger_entries(body)
    elapsed = time.perf_counter() - start
    assert len(entries) == 1, entries
    assert entries[0].task_id == "alpha", entries[0]
    assert elapsed < 2.0, f"parse_ledger_entries took {elapsed:.3f}s on 20,000 blanks — still quadratic?"


# ---- 20. `--criteria-state`: ledger coverage of a removed criterion is void --


import json  # noqa: E402
import os  # noqa: E402

import pytest  # noqa: E402

_NO_FLAG_BASELINE = {
    "spec_candidate_two_lines_two_covered.md": (
        "criteria: AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9\n"
        "covered: AC1, AC2\n"
        "candidates: AC3, AC4, AC5, AC6, AC7, AC8, AC9\n"
        "partial: none\n"
        "waiting: none\n"
        "entries-open: none\n"
        "entries-awaiting-operator: none\n"
        "entries-folded: none\n"
        "complete-eligible: yes\n"
    ),
    "spec_candidate_full_coverage.md": (
        "criteria: AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9\n"
        "covered: AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9\n"
        "candidates: none\n"
        "partial: none\n"
        "waiting: none\n"
        "entries-open: none\n"
        "entries-awaiting-operator: none\n"
        "entries-folded: none\n"
        "complete-eligible: yes\n"
    ),
    "spec_candidate_union_disjoint.md": (
        "criteria: AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9\n"
        "covered: AC1, AC3, AC2, AC4\n"
        "candidates: AC5, AC6, AC7, AC8, AC9\n"
        "partial: none\n"
        "waiting: none\n"
        "entries-open: none\n"
        "entries-awaiting-operator: none\n"
        "entries-folded: none\n"
        "complete-eligible: yes\n"
    ),
    "spec_candidate_partial_then_full.md": (
        "criteria: AC1, AC2, AC3, AC4, AC5, AC6, AC7, AC8, AC9\n"
        "covered: AC2\n"
        "candidates: AC1, AC3, AC4, AC5, AC6, AC7, AC8, AC9\n"
        "partial: none\n"
        "waiting: none\n"
        "entries-open: none\n"
        "entries-awaiting-operator: none\n"
        "entries-folded: none\n"
        "complete-eligible: yes\n"
    ),
}


def _spec(declared: list[str], ledger: list[str]) -> str:
    criteria = "\n".join(f"- **{c}.** A criterion." for c in declared)
    entries = "\n".join(ledger)
    return f"# Spec\n\n## Acceptance Criteria\n\n{criteria}\n\n## Slices\n\n{entries}\n"


def _entry(n: int, fields: str) -> str:
    return f"- **Slice {n}** — a value claim. (`task/s{n}`, closed 2026-01-0{n}, {fields})"


def _state(tmp_path: Path, declared, removed, record="spec/x") -> Path:
    path = tmp_path / "state.json"
    path.write_text(
        json.dumps({"record": record, "declared": declared, "removed": removed}),
        encoding="utf-8",
    )
    return path


def _run_flag(spec_body: str, state_path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GATE), "--criteria-state", str(state_path), *extra],
        input=spec_body,
        capture_output=True,
        text=True,
    )


def _reason_code(stderr: str) -> str | None:
    for line in stderr.splitlines():
        if line.startswith("candidate-set: reason-code: "):
            return line[len("candidate-set: reason-code: "):]
    return None


VOID_BODY = _spec(["AC1", "AC3"], [_entry(1, "covers AC1, AC2, AC3")])


@pytest.mark.parametrize("fixture", sorted(_NO_FLAG_BASELINE))
def test_no_flag_stdout_is_byte_identical_to_the_pre_change_output(fixture):
    r = _run((FIXTURES / fixture).read_text(encoding="utf-8"))
    assert r.returncode == 0, r.stderr
    assert r.stdout == _NO_FLAG_BASELINE[fixture]


def test_removed_criterion_coverage_is_void_and_the_rest_is_derived(tmp_path):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 0, r.stderr
    tokens = _tokens(r.stdout)
    assert tokens["criteria"] == "AC1, AC3"
    assert tokens["covered"] == "AC1, AC3"
    assert tokens["candidates"] == "none"
    assert tokens["partial"] == "none"
    assert tokens["complete-eligible"] == "yes"
    assert tokens["void"] == "AC2 (removed by amend)"


def test_the_base_lines_keep_their_positions_and_void_and_the_two_close_lines_follow(tmp_path):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    lines = r.stdout.splitlines()
    assert [ln.split(":")[0] for ln in lines] == [
        "criteria", "covered", "candidates", "partial", "waiting", "entries-open",
        "entries-awaiting-operator", "entries-folded",
        "complete-eligible", "void",
        "closed", "closed-uncounted",
    ]
    assert lines[-2:] == ["closed: none", "closed-uncounted: none"]
    assert lines[:9] == _run(_spec(["AC1", "AC3"], [_entry(1, "covers AC1, AC3")])).stdout.splitlines()


def test_the_same_input_without_the_flag_is_undeclared_with_a_hint_naming_the_flag():
    r = _run(VOID_BODY)
    assert r.returncode == 1
    assert _reason_code(r.stderr) == "undeclared-covered-identifier"
    assert "--criteria-state" in r.stderr


def test_the_hint_is_absent_when_the_flag_is_given_and_an_id_is_still_undeclared(tmp_path):
    body = _spec(["AC1", "AC3"], [_entry(1, "covers AC1, AC9")])
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 1
    assert _reason_code(r.stderr) == "undeclared-covered-identifier"
    assert "--criteria-state" not in r.stderr


def test_an_id_that_is_neither_declared_nor_removed_still_exits_1_with_the_flag(tmp_path):
    body = _spec(["AC1", "AC3"], [_entry(1, "covers AC1, AC2, AC9")])
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 1
    assert _reason_code(r.stderr) == "undeclared-covered-identifier"
    assert r.stdout == ""


def test_a_partial_token_on_a_removed_id_is_void_and_not_listed_as_partial(tmp_path):
    body = _spec(["AC1", "AC3"], [_entry(1, "covers AC1, partially covers AC2")])
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 0, r.stderr
    tokens = _tokens(r.stdout)
    assert tokens["partial"] == "none"
    assert tokens["covered"] == "AC1"
    assert tokens["candidates"] == "AC3"
    assert tokens["void"] == "AC2 (removed by amend)"


def test_a_partial_token_on_a_declared_id_is_not_voided(tmp_path):
    body = _spec(["AC1", "AC3"], [_entry(1, "covers AC1, partially covers AC3")])
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 0, r.stderr
    tokens = _tokens(r.stdout)
    assert tokens["partial"] == "AC3"
    assert tokens["void"] == "none"


def test_an_entry_whose_only_coverage_is_void_still_counts_as_a_modern_entry(tmp_path):
    body = _spec(["AC1", "AC3"], [_entry(1, "covers AC2")])
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 0, r.stderr
    tokens = _tokens(r.stdout)
    assert tokens["complete-eligible"] == "yes"
    assert tokens["covered"] == "none"
    assert tokens["void"] == "AC2 (removed by amend)"


def test_a_legacy_entry_still_makes_complete_eligible_no_with_the_flag(tmp_path):
    legacy = "- **Old** — a value claim. (`task/old`, closed 2026-01-01)"
    body = _spec(["AC1", "AC3"], [_entry(1, "covers AC2"), legacy])
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 0, r.stderr
    assert _tokens(r.stdout)["complete-eligible"] == "no"


def test_void_ids_are_deduplicated_and_in_numeric_order(tmp_path):
    body = _spec(
        ["AC1", "AC3"],
        [_entry(1, "covers AC10, AC2"), _entry(2, "partially covers AC2, AC10"), _entry(3, "covers AC1")],
    )
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2", "AC10"]))
    assert r.returncode == 0, r.stderr
    assert _tokens(r.stdout)["void"] == "AC2 (removed by amend), AC10 (removed by amend)"


def test_empty_removed_with_a_matching_declared_prints_void_none(tmp_path):
    r = _run_flag(FULL_COVERAGE, _state(tmp_path, [f"AC{i}" for i in range(1, 10)], []))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[9] == "void: none"
    assert r.stdout.splitlines()[:9] == _NO_FLAG_BASELINE["spec_candidate_full_coverage.md"].splitlines()


def test_a_declared_id_is_never_voided_even_when_the_state_lists_it_as_removed(tmp_path):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3"], ["AC1"]))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "criteria-state-contradicts-body"


def test_a_state_declaring_a_different_set_than_the_body_contradicts_it(tmp_path):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3", "AC4"], ["AC2"]))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "criteria-state-contradicts-body"
    assert r.stdout == ""


def test_a_state_captured_before_a_further_removal_contradicts_the_body(tmp_path):
    body = _spec(["AC1"], [_entry(1, "covers AC1, AC2, AC3")])
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "criteria-state-contradicts-body"


def test_a_state_declaring_the_same_ids_in_a_different_order_contradicts_the_body(tmp_path):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC3", "AC1"], ["AC2"]))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "criteria-state-contradicts-body"


def _write(tmp_path: Path, content: bytes) -> Path:
    path = tmp_path / "state.json"
    path.write_bytes(content)
    return path


_VALID = {"record": "spec/x", "declared": ["AC1", "AC3"], "removed": ["AC2"]}


def _variant(**overrides) -> bytes:
    data = {**_VALID, **overrides}
    for key, value in list(data.items()):
        if value is _DROP:
            del data[key]
    return json.dumps(data).encode()


_DROP = object()

_MALFORMED_CONTENTS = {
    "empty-file": b"",
    "not-json": b"{nope",
    "array": b'["AC2"]',
    "string": b'"AC2"',
    "null": b"null",
    "number": b"7",
    "missing-removed": _variant(removed=_DROP),
    "missing-declared": _variant(declared=_DROP),
    "missing-record": _variant(record=_DROP),
    "extra-key": _variant(extra=1),
    "removed-as-string": _variant(removed="AC2"),
    "declared-as-string": _variant(declared="AC1"),
    "removed-duplicate": _variant(removed=["AC2", "AC2"]),
    "removed-zero": _variant(removed=["AC0"]),
    "removed-leading-zero": _variant(removed=["AC02"]),
    "removed-wrong-prefix": _variant(removed=["X1"]),
    "removed-lowercase": _variant(removed=["ac2"]),
    "removed-trailing-newline": _variant(removed=["AC2\n"]),
    "removed-integer": _variant(removed=[1]),
    "removed-null-entry": _variant(removed=[None]),
    "declared-bad-entry": _variant(declared=["AC1", "nope"]),
    "record-integer": _variant(record=7),
    "record-null": _variant(record=None),
    "invalid-utf8": b'{"record": "\xff"}',
    "over-one-mib": b'{"record": "' + b"a" * (1024 * 1024) + b'", "declared": [], "removed": []}',
}


@pytest.mark.parametrize("name", sorted(_MALFORMED_CONTENTS))
def test_a_malformed_state_file_is_refused_as_malformed_criteria_state(tmp_path, name):
    r = _run_flag(VOID_BODY, _write(tmp_path, _MALFORMED_CONTENTS[name]))
    assert r.returncode == 2, r.stderr
    assert _reason_code(r.stderr) == "malformed-criteria-state"
    assert r.stdout == ""


def test_a_state_file_exactly_at_the_size_limit_is_read(tmp_path):
    prefix = b'{"record": "'
    suffix = b'", "declared": ["AC1", "AC3"], "removed": ["AC2"]}'
    pad = 1024 * 1024 - len(prefix) - len(suffix)
    r = _run_flag(VOID_BODY, _write(tmp_path, prefix + b"a" * pad + suffix))
    assert r.returncode == 0, r.stderr


def test_a_nonexistent_state_path_is_malformed(tmp_path):
    r = _run_flag(VOID_BODY, tmp_path / "missing.json")
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_a_directory_at_the_state_path_is_malformed(tmp_path):
    r = _run_flag(VOID_BODY, tmp_path)
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_a_symlink_to_a_valid_state_file_is_never_followed(tmp_path):
    real = _state(tmp_path, ["AC1", "AC3"], ["AC2"])
    link = tmp_path / "link.json"
    link.symlink_to(real)
    assert _run_flag(VOID_BODY, real).returncode == 0
    r = _run_flag(VOID_BODY, link)
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs mkfifo")
def test_a_fifo_at_the_state_path_is_refused_without_blocking(tmp_path):
    fifo = tmp_path / "fifo.json"
    os.mkfifo(fifo)
    r = subprocess.run(
        [sys.executable, str(GATE), "--criteria-state", str(fifo)],
        input=VOID_BODY,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_a_fifo_carrying_a_valid_state_is_refused(tmp_path):
    fifo = tmp_path / "fifo.json"
    os.mkfifo(fifo)
    payload = json.dumps({**_VALID}).encode()
    writer = os.open(fifo, os.O_RDWR)
    try:
        os.write(writer, payload)
        r = subprocess.run(
            [sys.executable, str(GATE), "--criteria-state", str(fifo)],
            input=VOID_BODY,
            capture_output=True,
            text=True,
            timeout=20,
        )
    finally:
        os.close(writer)
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_a_valid_state_padded_past_the_size_limit_is_refused(tmp_path):
    padded = json.dumps(_VALID).encode() + b" " * (1024 * 1024)
    r = _run_flag(VOID_BODY, _write(tmp_path, padded))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_a_hostile_id_shaped_string_in_the_state_file_is_never_echoed_raw(tmp_path):
    hostile = "AC2\x1b[31mINJECT\nreason-code: forged"
    for overrides in ({"removed": [hostile]}, {"declared": [hostile]}, {"record": hostile, "removed": ["AC2", "AC2"]}):
        r = _run_flag(VOID_BODY, _write(tmp_path, _variant(**overrides)))
        assert r.returncode == 2
        assert "INJECT" not in r.stderr + r.stdout
        assert "forged" not in r.stderr + r.stdout
        assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_a_hostile_removed_id_that_matches_the_grammar_is_the_only_form_echoed(tmp_path):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3"], ["AC2"], record="spec/x\x1b[31mINJECT"))
    assert r.returncode == 0, r.stderr
    assert "INJECT" not in r.stdout + r.stderr


def test_stdin_checks_keep_their_precedence_over_the_state_file(tmp_path):
    bad_state = _write(tmp_path, b"{nope")
    for body, code in (("", None), (MISSING_HEADING_SPEC, None), (ZERO_CRITERIA_SPEC, "zero-criterion-identifiers")):
        r = _run_flag(body, bad_state)
        assert r.returncode == 2
        assert _reason_code(r.stderr) != "malformed-criteria-state"
        if code:
            assert _reason_code(r.stderr) == code


def test_the_state_file_is_validated_before_the_ledger_is_read(tmp_path):
    body = _spec(["AC1", "AC3"], [_entry(1, "covers AC9"), _entry(2, "covers AC1,")])
    r = _run_flag(body, _write(tmp_path, b"{nope"))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_help_exits_zero_and_names_the_flag_without_reading_stdin():
    r = subprocess.run(
        [sys.executable, str(GATE), "--help"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert r.returncode == 0, r.stderr
    assert "--criteria-state" in r.stdout


def test_help_does_not_block_on_an_open_stdin():
    proc = subprocess.Popen(
        [sys.executable, str(GATE), "--help"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        out, _ = proc.communicate(timeout=20)
    finally:
        proc.kill()
    assert proc.returncode == 0
    assert "--criteria-state" in out


# ---- 21. `declared` is the body's own list; `removed` is strict ---------------


def test_a_declared_list_with_a_duplicate_and_a_non_canonical_id_is_accepted(tmp_path):
    ids = ["AC1", "AC2", "AC2", "AC007"]
    body = _spec(ids, [_entry(1, "covers AC1")])
    r = _run_flag(body, _state(tmp_path, ids, []))
    assert r.returncode == 0, r.stderr
    assert "covered: AC1" in r.stdout.splitlines()


@pytest.mark.parametrize("bad", ["ac1", "AC", "AC1x", "AC1\n", "A1", ""], ids=repr)
def test_a_declared_entry_that_is_not_an_ac_digits_string_is_still_malformed(tmp_path, bad):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", bad], []))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


@pytest.mark.parametrize(
    "removed",
    [["AC2", "AC2"], ["AC007"], ["AC" + "1" * 10], ["AC1" + "0" * 4999]],
    ids=["duplicate", "non-canonical", "ten-digits", "5000-digits"],
)
def test_removed_stays_strict_unique_canonical_and_bounded(tmp_path, removed):
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3"], removed))
    assert r.returncode == 2
    assert _reason_code(r.stderr) == "malformed-criteria-state"


def test_a_nine_digit_removed_id_is_accepted(tmp_path):
    big = "AC" + "9" * 9
    r = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3"], ["AC2", big]))
    assert r.returncode == 0, r.stderr


# ---- 22. `reopened` / `closed` marks are accepted and validated ---------------

_MARKED_BODY = _spec(["AC1", "AC2", "AC3"], [_entry(1, "covers AC1, AC2")])
_MARKED_BASE = {"record": "spec/x", "declared": ["AC1", "AC2", "AC3"], "removed": []}


def _marked(tmp_path: Path, **extra) -> Path:
    return _write(tmp_path, json.dumps({**_MARKED_BASE, **extra}).encode())


def test_a_state_carrying_both_marks_exits_zero_and_acts_on_them(tmp_path):
    r = _run_flag(
        _MARKED_BODY, _marked(tmp_path, reopened={"AC2": ["s1"], "AC3": []}, closed=["AC1"])
    )
    assert r.returncode == 0, r.stderr
    assert _tokens(r.stdout) == {
        "criteria": "AC1, AC2, AC3",
        "covered": "AC1",
        "candidates": "AC2, AC3",
        "partial": "none",
        "waiting": "none",
        "entries-open": "none",
        "entries-awaiting-operator": "none",
        "entries-folded": "none",
        "complete-eligible": "yes",
        "void": "AC2 (reopened by amend)",
        "closed": "AC1",
        "closed-uncounted": "none",
    }


def test_a_reopened_id_may_carry_an_empty_snapshot_list(tmp_path):
    r = _run_flag(_MARKED_BODY, _marked(tmp_path, reopened={"AC2": []}))
    assert r.returncode == 0, r.stderr


def test_each_mark_is_accepted_alone(tmp_path):
    assert _run_flag(_MARKED_BODY, _marked(tmp_path, reopened={"AC2": ["a.b_c-1"]})).returncode == 0
    assert _run_flag(_MARKED_BODY, _marked(tmp_path, closed=["AC3", "AC1"])).returncode == 0


_MALFORMED_MARKS = {
    "reopened-as-list": {"reopened": ["AC2"]},
    "reopened-as-string": {"reopened": "AC2"},
    "reopened-null": {"reopened": None},
    "closed-as-object": {"closed": {"AC2": []}},
    "closed-as-string": {"closed": "AC2"},
    "closed-null": {"closed": None},
    "reopened-empty-object": {"reopened": {}},
    "closed-empty-list": {"closed": []},
    "reopened-id-non-canonical": {"reopened": {"AC02": []}},
    "reopened-id-lowercase": {"reopened": {"ac2": []}},
    "closed-id-non-canonical": {"closed": ["AC02"]},
    "closed-id-not-a-string": {"closed": [2]},
    "closed-id-repeated": {"closed": ["AC2", "AC2"]},
    "closed-id-trailing-newline": {"closed": ["AC2\n"]},
    "snapshot-as-string": {"reopened": {"AC2": "first"}},
    "snapshot-as-object": {"reopened": {"AC2": {"first": 1}}},
    "snapshot-id-not-a-string": {"reopened": {"AC2": [7]}},
    "snapshot-id-null": {"reopened": {"AC2": [None]}},
    "snapshot-id-empty": {"reopened": {"AC2": [""]}},
    "snapshot-id-uppercase": {"reopened": {"AC2": ["First"]}},
    "snapshot-id-leading-dot": {"reopened": {"AC2": [".first"]}},
    "snapshot-id-slash": {"reopened": {"AC2": ["a/b"]}},
    "snapshot-id-space": {"reopened": {"AC2": ["a b"]}},
    "snapshot-id-trailing-newline": {"reopened": {"AC2": ["first\n"]}},
    "snapshot-id-repeated": {"reopened": {"AC2": ["first", "first"]}},
    "unknown-top-level-key": {"reopen": {"AC2": []}},
    "id-also-removed-in-reopened": {"declared": ["AC1", "AC3"], "removed": ["AC2"], "reopened": {"AC2": []}},
    "id-also-removed-in-closed": {"declared": ["AC1", "AC3"], "removed": ["AC2"], "closed": ["AC2"]},
    "id-in-both-reopened-and-closed": {"reopened": {"AC2": []}, "closed": ["AC2"]},
}


@pytest.mark.parametrize("name", sorted(_MALFORMED_MARKS))
def test_a_malformed_mark_is_refused_as_malformed_criteria_state(tmp_path, name):
    r = _run_flag(_MARKED_BODY, _marked(tmp_path, **_MALFORMED_MARKS[name]))
    assert r.returncode == 2, r.stderr
    assert _reason_code(r.stderr) == "malformed-criteria-state"
    assert r.stdout == ""


@pytest.mark.parametrize("mark", [{"reopened": {"AC9": []}}, {"closed": ["AC9"]}], ids=["reopened", "closed"])
def test_a_marked_id_the_body_does_not_declare_contradicts_the_body(tmp_path, mark):
    r = _run_flag(_MARKED_BODY, _marked(tmp_path, **mark))
    assert r.returncode == 2, r.stderr
    assert _reason_code(r.stderr) == "criteria-state-contradicts-body"
    assert r.stdout == ""


def test_a_hostile_mark_value_is_never_echoed_raw(tmp_path):
    hostile = "AC2\x1b[31mINJECT\nreason-code: forged"
    for mark in ({"closed": [hostile]}, {"reopened": {hostile: []}}, {"reopened": {"AC2": [hostile]}}):
        r = _run_flag(_MARKED_BODY, _marked(tmp_path, **mark))
        assert r.returncode == 2
        assert "INJECT" not in r.stderr + r.stdout
        assert "forged" not in r.stderr + r.stdout
        assert _reason_code(r.stderr) == "malformed-criteria-state"


# ---- 23. `reopened` voids a snapshot task's tokens; `closed` counts coverage ---

def _marked_run(tmp_path, ledger, declared=_MARKED_BASE["declared"], removed=(), **marks):
    path = _marked(tmp_path, declared=declared, removed=list(removed), **marks)
    r = _run_flag(_spec(declared, ledger), path)
    assert r.returncode == 0, r.stderr
    return _tokens(r.stdout)


def test_a_reopened_ids_full_coverage_by_a_snapshot_task_is_void_and_it_is_a_candidate(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC1, AC2")], reopened={"AC2": ["s1"]})
    assert t["covered"] == "AC1"
    assert t["candidates"] == "AC2, AC3"
    assert t["void"] == "AC2 (reopened by amend)"
    assert t["complete-eligible"] == "yes"


def test_a_later_entry_outside_the_snapshot_covers_the_reopened_id_again(tmp_path):
    t = _marked_run(
        tmp_path,
        [_entry(1, "covers AC1, AC2"), _entry(2, "covers AC2")],
        reopened={"AC2": ["s1"]},
    )
    assert t["covered"] == "AC1, AC2"
    assert t["candidates"] == "AC3"
    assert t["void"] == "AC2 (reopened by amend)"


def test_a_reopened_ids_partial_coverage_by_a_snapshot_task_is_void(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC1, partially covers AC2")], reopened={"AC2": ["s1"]})
    assert t["partial"] == "none"
    assert t["candidates"] == "AC2, AC3"
    assert t["void"] == "AC2 (reopened by amend)"


def test_a_later_entry_outside_the_snapshot_partially_covers_the_reopened_id_again(tmp_path):
    t = _marked_run(
        tmp_path,
        [_entry(1, "partially covers AC2"), _entry(2, "partially covers AC2")],
        reopened={"AC2": ["s1"]},
    )
    assert t["partial"] == "AC2"
    assert t["void"] == "AC2 (reopened by amend)"


def test_an_entry_whose_only_token_is_void_by_reopen_still_keeps_the_ledger_eligible(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC2")], reopened={"AC2": ["s1"]})
    assert t["complete-eligible"] == "yes"
    assert t["covered"] == "none"


def test_a_snapshot_task_s_tokens_on_other_ids_are_not_void(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC1, AC2, AC3")], reopened={"AC2": ["s1"]})
    assert t["covered"] == "AC1, AC3"


def test_a_reopened_id_with_an_empty_snapshot_changes_nothing(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC1, AC2")], reopened={"AC2": []})
    assert t["covered"] == "AC1, AC2"
    assert t["void"] == "none"


def test_a_snapshot_naming_a_task_no_longer_in_the_ledger_changes_nothing(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC1, AC2")], reopened={"AC2": ["gone"]})
    assert t["covered"] == "AC1, AC2"
    assert t["void"] == "none"


def test_reopened_and_removed_voids_are_merged_in_numeric_order(tmp_path):
    declared = ["AC1", "AC2", "AC3"]
    t = _marked_run(
        tmp_path,
        [_entry(1, "covers AC1, AC2, AC10")],
        declared=declared,
        removed=["AC10"],
        reopened={"AC2": ["s1"]},
    )
    assert t["void"] == "AC2 (reopened by amend), AC10 (removed by amend)"


def test_a_closed_ids_partial_coverage_counts_as_covered_and_leaves_partial(tmp_path):
    t = _marked_run(
        tmp_path, [_entry(1, "covers AC1, AC2, partially covers AC3")], closed=["AC3"]
    )
    assert t["covered"] == "AC1, AC2, AC3"
    assert t["partial"] == "none"
    assert t["candidates"] == "none"
    assert t["complete-eligible"] == "yes"
    assert t["closed"] == "AC3"
    assert t["closed-uncounted"] == "none"


def test_a_closed_id_no_entry_names_stays_a_candidate_and_is_uncounted(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC1, AC2")], closed=["AC3"])
    assert t["candidates"] == "AC3"
    assert t["closed"] == "none"
    assert t["closed-uncounted"] == "AC3"


def test_a_closed_ids_full_coverage_counts_as_covered_the_undo_path(tmp_path):
    t = _marked_run(tmp_path, [_entry(1, "covers AC1, AC2")], closed=["AC2"])
    assert t["covered"] == "AC1, AC2"
    assert t["closed"] == "AC2"


def test_closed_ids_are_split_between_the_two_lines_in_numeric_order(tmp_path):
    declared = ["AC1", "AC2", "AC3", "AC10"]
    t = _marked_run(
        tmp_path,
        [_entry(1, "covers AC10, partially covers AC2")],
        declared=declared,
        closed=["AC10", "AC3", "AC2", "AC1"],
    )
    assert t["closed"] == "AC2, AC10"
    assert t["closed-uncounted"] == "AC1, AC3"


def test_the_state_flag_lines_are_emitted_under_the_named_module_constants(tmp_path):
    r = _run_flag(_MARKED_BODY, _marked(tmp_path))
    keys = [ln.split(":")[0] for ln in r.stdout.splitlines()]
    assert keys == list(candidate_set.STDOUT_LINE_KEYS + candidate_set.CRITERIA_STATE_LINE_KEYS)
    reopened = _run_flag(_MARKED_BODY, _marked(tmp_path, reopened={"AC2": ["s1"]}))
    assert f"({candidate_set.VOID_REOPENED_ANNOTATION})" in reopened.stdout
    removed = _run_flag(VOID_BODY, _state(tmp_path, ["AC1", "AC3"], ["AC2"]))
    assert f"({candidate_set.VOID_REMOVED_ANNOTATION})" in removed.stdout


# ---------------------------------------------------------------------------
# `## Waiting`: a criterion whose check is waiting is not a candidate, and
# nothing completes while one waits.
# ---------------------------------------------------------------------------

_THREE = ["AC1", "AC2", "AC3"]
_AC1_COVERED = [_entry(1, "covers AC1")]


def _waiting_entry(ac: str, status: str = "waiting", slice_id: str = "building") -> str:
    return (
        f"- **{ac}.** pending check — task/{slice_id}\n"
        "  - check: look at it\n"
        "  - how: open it\n"
        "  - changed behaviour: no\n"
        f"  - 2026-11-02 {status}: words"
    )


def _with_waiting(body: str, *entries: str) -> str:
    return body + "\n## Waiting\n\n" + "\n\n".join(entries) + "\n"


def _waiting_run(declared, ledger, *entries):
    r = _run(_with_waiting(_spec(declared, ledger), *entries))
    assert r.returncode == 0, r.stderr
    return _tokens(r.stdout)


def test_a_waiting_criterion_leaves_candidates_and_blocks_completion():
    t = _waiting_run(_THREE, _AC1_COVERED, _waiting_entry("AC2"))
    assert t["candidates"] == "AC3"
    assert t["waiting"] == "AC2"
    assert t["complete-eligible"] == "no"


def test_the_waiting_line_sits_after_partial_and_before_complete_eligible():
    r = _run(_with_waiting(_spec(_THREE, _AC1_COVERED), _waiting_entry("AC2")))
    assert [ln.split(":")[0] for ln in r.stdout.splitlines()] == [
        "criteria", "covered", "candidates", "partial",
        "waiting", "entries-open", "entries-awaiting-operator", "entries-folded", "complete-eligible",
    ]


def test_a_failed_entry_excludes_nothing_and_lists_nothing_as_waiting():
    t = _waiting_run(_THREE, _AC1_COVERED, _waiting_entry("AC2", "failed"))
    assert t["candidates"] == "AC2, AC3"
    assert t["waiting"] == "none"
    assert t["complete-eligible"] == "yes"


@pytest.mark.parametrize("status", ["released", "passed"])
def test_a_released_or_passed_entry_excludes_nothing(status):
    t = _waiting_run(_THREE, _AC1_COVERED, _waiting_entry("AC2", status))
    assert t["candidates"] == "AC2, AC3"
    assert t["covered"] == "AC1"
    assert t["waiting"] == "none"


def test_a_closed_entry_excludes_nothing_where_a_waiting_entry_on_the_same_criterion_does():
    closed = _waiting_run(_THREE, _AC1_COVERED, _waiting_entry("AC2", "closed"))
    assert closed["candidates"] == "AC2, AC3"
    assert closed["waiting"] == "none"
    assert closed["complete-eligible"] == "yes"
    still = _waiting_run(_THREE, _AC1_COVERED, _waiting_entry("AC2"))
    assert still["candidates"] == "AC3"
    assert still["waiting"] == "AC2"


def _set_aside_entry(ac: str, status: str = "waiting") -> str:
    lines = [
        f"- **{ac}.** set aside",
        "  - waits on: the vendor ships the API",
        "  - 2026-11-02 waiting: set aside by a slice pass",
    ]
    if status != "waiting":
        lines.append(f"  - 2026-11-03 {status}: the operator's words")
    return "\n".join(lines)


def test_a_waiting_set_aside_entry_removes_only_its_criterion_from_candidates_and_lists_it_as_waiting():
    t = _waiting_run(_THREE, _AC1_COVERED, _set_aside_entry("AC2"))
    assert t["candidates"] == "AC3"
    assert t["waiting"] == "AC2"
    assert t["covered"] == "AC1"
    assert t["complete-eligible"] == "no"


def test_a_released_set_aside_entry_leaves_its_criterion_a_candidate():
    t = _waiting_run(_THREE, _AC1_COVERED, _set_aside_entry("AC2", "released"))
    assert t["candidates"] == "AC2, AC3"
    assert t["waiting"] == "none"


def test_only_the_latest_history_line_decides_whether_an_entry_waits():
    reawakened = _waiting_entry("AC2", "failed") + "\n  - 2026-11-03 waiting: again"
    assert _waiting_run(_THREE, _AC1_COVERED, reawakened)["waiting"] == "AC2"
    answered = _waiting_entry("AC2", "waiting") + "\n  - 2026-11-03 failed: no"
    t = _waiting_run(_THREE, _AC1_COVERED, answered)
    assert t["waiting"] == "none"
    assert t["candidates"] == "AC2, AC3"


def test_a_partially_covered_waiting_criterion_is_excluded_but_stays_partial():
    t = _waiting_run(_THREE, [_entry(1, "covers AC1, partially covers AC2")], _waiting_entry("AC2"))
    assert t["candidates"] == "AC3"
    assert t["partial"] == "AC2"
    assert t["waiting"] == "AC2"


def test_everything_covered_but_one_waiting_criterion_is_not_complete():
    ledger = [_entry(1, "covers AC1, AC3, partially covers AC2")]
    t = _waiting_run(_THREE, ledger, _waiting_entry("AC2"))
    assert t["candidates"] == "none"
    assert t["complete-eligible"] == "no"


def test_the_same_spec_with_that_entry_failed_offers_it_and_keeps_todays_eligibility():
    ledger = [_entry(1, "covers AC1, AC3, partially covers AC2")]
    t = _waiting_run(_THREE, ledger, _waiting_entry("AC2", "failed"))
    assert t["candidates"] == "AC2"
    assert t["complete-eligible"] == "yes"


def test_any_waiting_entry_for_a_criterion_excludes_it():
    entries = (_waiting_entry("AC2", "failed", "one"), _waiting_entry("AC2", "waiting", "two"))
    t = _waiting_run(_THREE, _AC1_COVERED, *entries)
    assert t["candidates"] == "AC3"
    assert t["waiting"] == "AC2"


def test_waiting_lists_identifiers_in_declared_order_without_repeats():
    entries = (_waiting_entry("AC3"), _waiting_entry("AC2", slice_id="a"), _waiting_entry("AC2", slice_id="b"))
    assert _waiting_run(_THREE, [], *entries)["waiting"] == "AC2, AC3"


def test_an_unparseable_waiting_section_fails_closed_naming_the_parsers_code():
    body = _with_waiting(_spec(_THREE, _AC1_COVERED), "an unmarked sentinel-prose line")
    r = _run(body)
    assert r.returncode == 2
    assert r.stdout == ""
    assert _reason_code(r.stderr) == "malformed-waiting-section"
    assert "unmarked-prose" in r.stderr
    assert "sentinel-prose" not in r.stderr


def test_an_undeclared_waiting_identifier_excludes_nothing_but_blocks_completion():
    t = _waiting_run(_THREE, _AC1_COVERED, _waiting_entry("AC9"))
    assert t["candidates"] == "AC2, AC3"
    assert t["waiting"] == "none"
    assert t["complete-eligible"] == "no"


def test_a_spec_with_no_waiting_section_prints_todays_lines_plus_waiting_none():
    expected = (FIXTURES / "candidate_set_pre_waiting_output_multi_covers_with_partial.txt").read_text(
        encoding="utf-8"
    )
    spec = (FIXTURES / "spec_candidate_multi_covers_with_partial.md").read_text(encoding="utf-8")
    r = _run(spec)
    assert r.returncode == 0, r.stderr
    assert r.stdout == expected.replace(
        "complete-eligible",
        "waiting: none\nentries-open: none\nentries-awaiting-operator: none\nentries-folded: none\ncomplete-eligible",
    )


def test_the_criteria_state_lines_still_follow_complete_eligible_in_order(tmp_path):
    body = _with_waiting(_spec(["AC1", "AC3"], [_entry(1, "covers AC1")]), _waiting_entry("AC3"))
    r = _run_flag(body, _state(tmp_path, ["AC1", "AC3"], []))
    assert r.returncode == 0, r.stderr
    assert [ln.split(":")[0] for ln in r.stdout.splitlines()] == [
        "criteria", "covered", "candidates", "partial",
        "waiting", "entries-open", "entries-awaiting-operator", "entries-folded", "complete-eligible",
        "void", "closed", "closed-uncounted",
    ]
    assert _tokens(r.stdout)["waiting"] == "AC3"


# ---------------------------------------------------------------------------
# `## Follow-ups`: an open or folded entry holds the loop open; done and
# dropped entries do not.
# ---------------------------------------------------------------------------

_ALL_COVERED = [_entry(1, "covers AC1, AC2, AC3")]


def _followup(n: int, status: str) -> str:
    return (
        f"- **F{n}.** Title {n}\n"
        f"  - status: {status}\n"
        "  - what: something is wrong\n"
        "  - where: `a/b.py`\n"
        "  - found: during review\n"
    )


def _with_followups(body: str, *entries: str) -> str:
    return body + "\n## Follow-ups\n\n" + "".join(entries)


def _followups_run(ledger, *entries):
    r = _run(_with_followups(_spec(_THREE, ledger), *entries))
    assert r.returncode == 0, r.stderr
    return _tokens(r.stdout)


def test_an_open_entry_is_listed_and_blocks_completion_when_every_criterion_is_covered():
    t = _followups_run(_ALL_COVERED, _followup(1, "open"))
    assert t["candidates"] == "none"
    assert t["entries-open"] == "F1"
    assert t["entries-folded"] == "none"
    assert t["complete-eligible"] == "no"


def test_a_folded_entry_is_listed_and_blocks_completion():
    t = _followups_run(_ALL_COVERED, _followup(1, "folded into task/x"))
    assert t["entries-open"] == "none"
    assert t["entries-folded"] == "F1"
    assert t["complete-eligible"] == "no"


def test_done_and_dropped_entries_appear_in_neither_token_and_complete_eligible_stays_yes():
    t = _followups_run(_ALL_COVERED, _followup(1, "done by task/x"), _followup(2, "dropped: nowhere: not needed"))
    assert t["entries-open"] == "none"
    assert t["entries-folded"] == "none"
    assert t["complete-eligible"] == "yes"


def test_entry_ids_are_listed_in_section_order_per_status():
    t = _followups_run(
        _ALL_COVERED,
        _followup(3, "open"), _followup(1, "folded into task/x"), _followup(2, "open"),
        _followup(4, "folded into task/y"),
    )
    assert t["entries-open"] == "F3, F2"
    assert t["entries-folded"] == "F1, F4"


def test_a_spec_with_no_followups_section_prints_none_for_both_and_its_other_lines_are_unchanged():
    r = _run(_spec(_THREE, _ALL_COVERED))
    assert r.returncode == 0, r.stderr
    assert r.stdout == (
        "criteria: AC1, AC2, AC3\n"
        "covered: AC1, AC2, AC3\n"
        "candidates: none\n"
        "partial: none\n"
        "waiting: none\n"
        "entries-open: none\n"
        "entries-awaiting-operator: none\n"
        "entries-folded: none\n"
        "complete-eligible: yes\n"
    )


def test_open_entries_do_not_change_the_candidates_of_uncovered_criteria():
    with_entries = _followups_run([_entry(1, "covers AC1")], _followup(1, "open"), _followup(2, "folded into task/x"))
    without = _tokens(_run(_spec(_THREE, [_entry(1, "covers AC1")])).stdout)
    assert with_entries["candidates"] == without["candidates"] == "AC2, AC3"
    assert with_entries["entries-open"] == "F1"
    assert with_entries["entries-folded"] == "F2"


_DROP = "  - verdict: drop: nowhere: a duplicate\n"
_KEPT = "  - verdict: kept by operator\n"


def test_an_open_entry_awaiting_the_operator_is_listed_apart_and_keeps_completion_blocked():
    awaiting = _followups_run(_ALL_COVERED, _followup(1, "open") + _DROP, _followup(2, "open"))
    assert awaiting["entries-awaiting-operator"] == "F1"
    assert awaiting["entries-open"] == "F2"
    only = _followups_run(_ALL_COVERED, _followup(1, "open") + _DROP)
    assert only["entries-awaiting-operator"] == "F1"
    assert only["entries-open"] == "none"
    assert only["complete-eligible"] == "no"
    kept = _followups_run(_ALL_COVERED, _followup(1, "open") + _DROP + _KEPT)
    assert kept["entries-awaiting-operator"] == "none"
    assert kept["entries-open"] == "F1"


@pytest.mark.parametrize(
    ("followups", "open_ids", "folded_ids"),
    [
        ([], "none", "none"),
        ([_followup(1, "open")], "F1", "none"),
        ([_followup(1, "open"), _followup(2, "open"), _followup(3, "folded into task/P")], "F1, F2", "F3"),
    ],
)
def test_the_entry_lines_sit_between_waiting_and_complete_eligible_and_list_the_ids(
    tmp_path, followups, open_ids, folded_ids
):
    body = _with_followups(_spec(_THREE, _ALL_COVERED), *followups)
    r = _run_flag(body, _state(tmp_path, _THREE, []))
    pairs = [ln.split(": ", 1) for ln in r.stdout.splitlines()]
    keys = [k for k, _ in pairs]
    assert keys[keys.index("waiting") + 1 : keys.index("complete-eligible")] == [
        "entries-open", "entries-awaiting-operator", "entries-folded",
    ]
    values = dict(pairs)
    assert (values["entries-open"], values["entries-folded"]) == (open_ids, folded_ids)


@pytest.mark.parametrize(
    ("section", "code"),
    [
        ("- **F1.** Title\n  - status: pending\n  - what: w\n  - where: `a/b.py`\n  - found: f\n", "malformed-entry"),
        ("an unmarked sentinel-prose line\n", "malformed-entry"),
        (_followup(1, "open") + "\n## Follow-ups\n\n" + _followup(2, "open"), "duplicate-followups-heading"),
    ],
)
def test_a_malformed_followups_section_refuses_naming_the_parsers_code(section, code):
    r = _run(_spec(_THREE, _ALL_COVERED) + "\n## Follow-ups\n\n" + section)
    assert r.returncode == 2
    assert r.stdout == ""
    assert _reason_code(r.stderr) == "malformed-followups-section"
    assert code in r.stderr
    assert "sentinel-prose" not in r.stderr


@pytest.mark.parametrize(
    ("fixture", "open_ids", "folded_ids"),
    [
        ("followups_section_six_entries.md", "F3, F4, F6", "F1, F2, F5"),
        (
            "followups_section_eleven_entries.md",
            "F1, F2, F3, F4, F5, F6, F7, F8, F9, F10, F11",
            "none",
        ),
    ],
)
def test_a_followups_section_copied_from_a_real_spec_parses(fixture, open_ids, folded_ids):
    section = (FIXTURES / fixture).read_text(encoding="utf-8")
    r = _run(_spec(_THREE, _ALL_COVERED) + "\n" + section)
    assert r.returncode == 0, r.stderr
    t = _tokens(r.stdout)
    listed = [i for key in ("entries-open", "entries-folded") for i in t[key].split(", ") if i != "none"]
    assert len(listed) == section.count("\n- **F")
    assert (t["entries-open"], t["entries-folded"]) == (open_ids, folded_ids)


def test_a_followups_out_of_scope_heading_is_not_the_section():
    r = _run(_spec(_THREE, _ALL_COVERED) + "\n## Follow-ups (out of scope)\n\nan unmarked sentinel-prose line\n")
    assert r.returncode == 0, r.stderr
    t = _tokens(r.stdout)
    assert t["entries-open"] == t["entries-folded"] == "none"
    assert t["complete-eligible"] == "yes"
