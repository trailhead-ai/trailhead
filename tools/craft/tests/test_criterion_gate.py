"""Tests for the criterion content gate.

The gate reads a spec body on stdin and enforces two bars over every
criterion under `## Acceptance Criteria`: no implementation identifier
(AC3), and exactly one sanctioned verification method (AC4). It reuses
`covers_gate.parse_criteria_with_text` (the sibling accessor to
`parse_criteria`) for the walk, and `observation_gate._SANCTIONED_METHODS`
for the accepted method vocabulary — never re-deriving either.

Fixtures are synthetic spec bodies under `tests/fixtures/` — except
`crit_live_spec_ac1_to_ac9.md` (captured verbatim from
`spec/acceptance-criteria-are-atomic-assertions-a-slice-carries`) and
`crit_live_legacy_draft.md` (captured verbatim from a real draft spec that
takes the legacy carve-out).

Exit-code contract (matches the sibling gates):
  0 → certified — every criterion is clean, stdout names each identifier
      with its declared method
  1 → integrity violation — a refused code-location span, a missing/bad
      verification trailer, or an unidentified bullet in a section that
      also declares identifiers (prints a `reason:` line)
  2 → could not certify — fail-closed: empty/non-UTF-8 stdin, no
      `## Acceptance Criteria` heading, a spec declaring zero criterion
      identifiers (`reason-code: zero-criterion-identifiers`), a second
      unmasked heading (`reason-code: duplicate-acceptance-criteria-heading`),
      or the document ending inside an open fence/comment
      (`reason-code: unterminated-masked-region`)
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _lore_runner import LoreRunner, seam_env

REPO_ROOT = Path(__file__).parent.parent
GATE = REPO_ROOT / "plugins" / "craft" / "scripts" / "criterion_gate.py"
FIXTURES = Path(__file__).parent / "fixtures"
SCRIPTS = REPO_ROOT / "plugins" / "craft" / "scripts"

sys.path.insert(0, str(SCRIPTS))
import criterion_gate  # noqa: E402
import gate_plumbing  # noqa: E402


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _run(spec_body: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GATE)], input=spec_body, capture_output=True, text=True
    )


ALL_CLEAN = _fixture("crit_all_clean.md")
ZERO_IDENTIFIERS = _fixture("crit_zero_identifiers.md")
REFUSED_CODE_LOCATION = _fixture("crit_refused_code_location.md")
ALLOW_FORMS = _fixture("crit_allow_forms.md")
REFUSE_FORMS = _fixture("crit_refuse_forms.md")
NO_TRAILER = _fixture("crit_no_trailer.md")
UNSANCTIONED_TOKEN = _fixture("crit_unsanctioned_token.md")
TWO_METHODS = _fixture("crit_two_methods.md")
AC_HEADING_IN_FENCE = _fixture("crit_ac_heading_in_fence.md")
CRITERION_IN_FENCE = _fixture("crit_criterion_in_fence.md")
CRITERION_IN_HTML_COMMENT = _fixture("crit_criterion_in_html_comment.md")
DUPLICATE_HEADING = _fixture("crit_duplicate_heading.md")
UNTERMINATED_FENCE = _fixture("crit_unterminated_fence.md")
UNTERMINATED_HTML_COMMENT = _fixture("crit_unterminated_html_comment.md")
INVISIBLE_TRAILER = _fixture("crit_invisible_trailer.md")
ACCENTED_PROSE = _fixture("crit_accented_prose.md")
LIVE_SPEC_AC1_TO_AC9 = _fixture("crit_live_spec_ac1_to_ac9.md")
LIVE_LEGACY_DRAFT = _fixture("crit_live_legacy_draft.md")
MULTIPLE_VIOLATIONS = _fixture("crit_multiple_violations.md")
MIXED_IDENTIFIERS = _fixture("crit_mixed_identifiers.md")
CREDENTIAL_SPAN = _fixture("crit_credential_span.md")
CAMELCASE_BOUNDARY = _fixture("crit_camelcase_boundary.md")
CREDENTIAL_TRAILER = _fixture("crit_credential_trailer.md")
CREDENTIAL_UNSANCTIONED_METHOD = _fixture("crit_credential_unsanctioned_method.md")
CREDENTIAL_UNIDENTIFIED_BULLET = _fixture("crit_credential_unidentified_bullet.md")
SUBBULLET_IDENTIFIER_LEAK = _fixture("crit_subbullet_identifier_leak.md")
TWO_TRAILERS = _fixture("crit_two_trailers.md")
LOOSE_LIST_SUBBULLET_LEAK = _fixture("crit_loose_list_subbullet_leak.md")
LOOSE_LIST_TRAILER_CONTINUATION = _fixture("crit_loose_list_trailer_continuation.md")
CONTROL_BYTE_SPAN = _fixture("crit_control_byte_span.md")
CREDENTIAL_BOUNDARY_TRUNCATION = _fixture("crit_credential_boundary_truncation.md")

_ZERO_CRITERIA_REASON_CODE = "reason-code: zero-criterion-identifiers"
_DUPLICATE_HEADING_REASON_CODE = "reason-code: duplicate-acceptance-criteria-heading"
_UNTERMINATED_REGION_REASON_CODE = "reason-code: unterminated-masked-region"

_SANCTIONED_METHODS = {"automated-assertion", "design-doc-review", "manual-check"}


# ---- item 1: clean spec certifies, stdout names identifier + method ------


def test_all_clean_spec_exits_0_and_names_each_identifier_with_its_method():
    r = _run(ALL_CLEAN)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "AC1" in r.stdout and "automated-assertion" in r.stdout
    assert "AC2" in r.stdout and "design-doc-review" in r.stdout
    assert "AC3" in r.stdout and "manual-check" in r.stdout


# ---- item 2: zero identifiers takes the legacy carve-out ------------------


def test_zero_criterion_identifiers_exits_2_with_carveout_reason_code():
    r = _run(ZERO_IDENTIFIERS)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _ZERO_CRITERIA_REASON_CODE in r.stderr


# ---- item 3: refused span names both criterion and span -------------------


def test_refused_code_location_span_exits_1_naming_criterion_and_span():
    r = _run(REFUSED_CODE_LOCATION)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC2" in r.stderr
    assert "event_id" in r.stderr


# ---- item 4: each allowed product-surface form certifies ------------------


def test_each_allowed_product_surface_form_certifies():
    r = _run(ALLOW_FORMS)
    assert r.returncode == 0, r.stderr + r.stdout
    for identifier in ("AC1", "AC2", "AC3", "AC4", "AC5"):
        assert identifier in r.stdout


# ---- item 5: each refused code-location form refuses ----------------------


def test_each_refused_code_location_form_refuses():
    r = _run(REFUSE_FORMS)
    assert r.returncode == 1, r.stderr + r.stdout
    for identifier in ("AC1", "AC2", "AC3", "AC4", "AC5"):
        assert identifier in r.stderr, f"{identifier} missing from: {r.stderr}"


# ---- item 6: no verification trailer ---------------------------------------


def test_no_verification_trailer_exits_1_naming_identifier():
    r = _run(NO_TRAILER)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC2" in r.stderr


# ---- item 7: unsanctioned method token -------------------------------------


def test_unsanctioned_method_token_exits_1_naming_token_and_identifier():
    r = _run(UNSANCTIONED_TOKEN)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC2" in r.stderr
    assert "manual-testing" in r.stderr


def test_unsanctioned_method_refusal_lists_all_three_sanctioned_tokens():
    """Item 16: the refusal names the remedy, not just the fault."""
    r = _run(UNSANCTIONED_TOKEN)
    assert r.returncode == 1, r.stderr + r.stdout
    for method in _SANCTIONED_METHODS:
        assert method in r.stderr, f"{method} missing from remedy text: {r.stderr}"


# ---- item 8: exactly one method ---------------------------------------------


def test_trailer_naming_two_methods_exits_1():
    r = _run(TWO_METHODS)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC2" in r.stderr


# ---- item 9: spaced and hyphenated spellings both certify (executed) -------


def _spec_with_trailer(method_text: str) -> str:
    return (
        "## Acceptance Criteria\n\n"
        f"- **AC1.** A clean criterion. *Verified by: {method_text}.*\n\n"
        "## Non-Goals\n\nn/a — fixture only.\n"
    )


def test_spaced_and_hyphenated_spellings_of_sanctioned_methods_certify():
    for spaced, hyphenated in (
        ("automated assertion", "automated-assertion"),
        ("design doc review", "design-doc-review"),
        ("manual check", "manual-check"),
    ):
        r_spaced = _run(_spec_with_trailer(spaced))
        assert r_spaced.returncode == 0, f"{spaced!r}: {r_spaced.stderr}"
        assert hyphenated in r_spaced.stdout

        r_hyphenated = _run(_spec_with_trailer(hyphenated))
        assert r_hyphenated.returncode == 0, f"{hyphenated!r}: {r_hyphenated.stderr}"
        assert hyphenated in r_hyphenated.stdout


def test_accepted_method_set_is_derived_by_executing_the_gate():
    """Never import the gate's own constant and compare it to itself — run
    every candidate token through the gate and observe the exit code, the
    discipline `test_verification_method_vocabulary.py` establishes."""
    candidates = _SANCTIONED_METHODS | {"manual-testing", "peer-review", "code-review"}
    accepted = set()
    for token in candidates:
        r = _run(_spec_with_trailer(token))
        if r.returncode == 0:
            accepted.add(token)
        else:
            assert r.returncode == 1, f"{token!r} produced {r.returncode}: {r.stderr}"
    assert accepted == _SANCTIONED_METHODS


# ---- item 10: empty / non-UTF-8 stdin never exit 0 -------------------------


def test_empty_stdin_exits_2():
    r = _run("")
    assert r.returncode == 2, r.stderr + r.stdout
    assert "reason-code: empty-stdin" in r.stderr


def test_non_utf8_stdin_exits_2():
    r = subprocess.run(
        [sys.executable, str(GATE)], input=b"\xff\xfe\x00garbage", capture_output=True
    )
    assert r.returncode == 2, r.stderr + r.stdout
    assert b"reason-code: non-utf8-stdin" in r.stderr


# ---- item 11: forged-structure class ---------------------------------------


def test_ac_heading_inside_fence_is_invisible_to_heading_search():
    r = _run(AC_HEADING_IN_FENCE)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _ZERO_CRITERIA_REASON_CODE not in r.stderr


def test_criterion_bullet_inside_fence_is_invisible_to_scan():
    r = _run(CRITERION_IN_FENCE)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "AC99" not in r.stdout


def test_criterion_bullet_inside_html_comment_is_invisible_to_scan():
    r = _run(CRITERION_IN_HTML_COMMENT)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "AC99" not in r.stdout


def test_duplicate_ac_heading_exits_2_with_inherited_reason_code():
    r = _run(DUPLICATE_HEADING)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _DUPLICATE_HEADING_REASON_CODE in r.stderr


# ---- item 12: unterminated-region class ------------------------------------


def test_unterminated_fence_exits_2_never_0():
    r = _run(UNTERMINATED_FENCE)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _UNTERMINATED_REGION_REASON_CODE in r.stderr


def test_unterminated_html_comment_exits_2_never_0():
    r = _run(UNTERMINATED_HTML_COMMENT)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _UNTERMINATED_REGION_REASON_CODE in r.stderr


# ---- item 13: invisible-content class --------------------------------------


def test_trailer_of_only_invisible_unicode_does_not_satisfy_names_a_method():
    r = _run(INVISIBLE_TRAILER)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC2" in r.stderr


def test_accented_non_ascii_prose_still_certifies():
    r = _run(ACCENTED_PROSE)
    assert r.returncode == 0, r.stderr + r.stdout


# ---- item 14: live-shape fixtures -------------------------------------------


def test_live_spec_nine_criteria_certify():
    r = _run(LIVE_SPEC_AC1_TO_AC9)
    assert r.returncode == 0, r.stderr + r.stdout
    for n in range(1, 10):
        assert f"AC{n}" in r.stdout


def test_live_legacy_draft_spec_takes_the_carveout():
    r = _run(LIVE_LEGACY_DRAFT)
    assert r.returncode == 2, r.stderr + r.stdout
    assert _ZERO_CRITERIA_REASON_CODE in r.stderr


# ---- item 15: every failing criterion named in one pass ---------------------


def test_three_distinct_violations_named_in_a_single_refusal():
    r = _run(MULTIPLE_VIOLATIONS)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC2" in r.stderr
    assert "AC3" in r.stderr
    assert "AC4" in r.stderr


# ---- item 17: mixed-identifier sections -------------------------------------


def test_mixed_identifier_section_gates_identified_and_refuses_unidentified():
    r = _run(MIXED_IDENTIFIERS)
    assert r.returncode == 1, r.stderr + r.stdout
    # the identified bullets are clean; only the unidentified bullet refuses
    assert "AC1" not in r.stderr
    assert "AC2" not in r.stderr


# ---- item 18: credential-scrubbed refusal output -----------------------------


def test_credential_shaped_span_refuses_without_reproducing_the_secret():
    r = _run(CREDENTIAL_SPAN)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "sk_live_Zq7Kd2" not in r.stderr
    assert "AC1" in r.stderr


# ---- CamelCase boundary (both directions), per U1's binding correction ------


def test_camelcase_genuine_alternation_refuses_and_allcaps_certifies():
    r = _run(CAMELCASE_BOUNDARY)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC1" in r.stderr
    assert "AC2" not in r.stderr


# ---- credential scrub is a class, applied at the single output point --------
# Fix for the correctness-review finding: the scrub was applied to the
# offending-span path only, leaving the two-method trailer message, the
# unsanctioned-method message, and the unidentified-bullet snippet unscrubbed.
# Each of these three sites is exercised independently below.


def test_two_method_trailer_message_does_not_reproduce_a_credential_token():
    r = _run(CREDENTIAL_TRAILER)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "Kq7Zd2Mx9Vb4Nr6Tj8Wc3Hy5Ps1Lg0Fa7Ue2Sd4R" not in r.stderr
    assert "AC1" in r.stderr


def test_unsanctioned_method_message_does_not_reproduce_a_credential_token():
    r = _run(CREDENTIAL_UNSANCTIONED_METHOD)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "sk_live_zq7kd2" not in r.stderr
    assert "sk_live_Zq7Kd2" not in r.stderr
    assert "AC1" in r.stderr


def test_unidentified_bullet_snippet_does_not_reproduce_a_credential_token():
    r = _run(CREDENTIAL_UNIDENTIFIED_BULLET)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "password=hunter2supersecretvalue" not in r.stderr


# ---- AC3 sub-bullet text is not an escape hatch ------------------------------


def test_implementation_identifier_hidden_in_a_sub_bullet_is_refused():
    """A criterion whose sub-bullet names an implementation identifier must
    refuse — the spec defines a sub-bullet as qualifying its parent
    criterion, so its text is part of what AC3 scans."""
    r = _run(SUBBULLET_IDENTIFIER_LEAK)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC1" in r.stderr
    assert "covers_gate.py:191" in r.stderr


def test_implementation_identifier_hidden_in_a_loose_list_sub_bullet_is_refused():
    """A blank line between a criterion's own line and its sub-bullet does not
    end the criterion — per CommonMark's loose-list rule, the item continues
    until the next top-level bullet, a heading, or a dedent to column zero. A
    sub-bullet separated from its parent by a blank line still qualifies that
    parent, so its text is still part of what AC3 scans."""
    r = _run(LOOSE_LIST_SUBBULLET_LEAK)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC1" in r.stderr
    assert "covers_gate.py:191" in r.stderr


def test_trailer_in_a_loose_list_continuation_paragraph_certifies():
    """A verification trailer that lives in its own paragraph, separated from
    the criterion's own line by a blank line, is still part of the criterion
    block — the same loose-list continuation that keeps a sub-bullet attached
    to its parent keeps a continuation paragraph attached too."""
    r = _run(LOOSE_LIST_TRAILER_CONTINUATION)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "AC1: automated-assertion" in r.stdout


# ---- AC4 "exactly one" holds across separate trailers, not just within one --


def test_two_separate_verification_trailers_on_one_criterion_refuses():
    r = _run(TWO_TRAILERS)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "AC1" in r.stderr


# ---- AC3 does not false-positive on a purely numeric dotted literal ---------


def _spec_with_span(span_text: str) -> str:
    return (
        "## Acceptance Criteria\n\n"
        f"- **AC1.** A criterion naming `{span_text}`. *Verified by: automated assertion.*\n\n"
        "## Non-Goals\n\nn/a — fixture only.\n"
    )


def test_purely_numeric_dotted_literals_do_not_false_positive_as_paths():
    for literal in ("2.0", "3.11", "v2.1", "99.9", "1.2.3"):
        r = _run(_spec_with_span(literal))
        assert r.returncode == 0, f"{literal!r} incorrectly refused: {r.stderr}"


def test_real_paths_with_extensions_still_refuse():
    for path in ("main.py", "CLAUDE.md", "migrations/008_streams.sql", "workspace-join.ts"):
        r = _run(_spec_with_span(path))
        assert r.returncode == 1, f"{path!r} incorrectly certified: {r.stdout}"


# ---- the allow-list wins over a widened refuse pattern (ordering pin) -------


def test_widened_refuse_pattern_still_loses_to_the_allow_list():
    """The allow-list is checked first, by construction. Widen a refuse
    pattern until it also matches an allow-listed shape (a CLI flag) and
    confirm the span still classifies as "allow" — the condition under which
    the inert allow-list is kept, per the plan's End Phases note."""
    original = list(criterion_gate._REFUSE_SPAN_PATTERNS)
    criterion_gate._REFUSE_SPAN_PATTERNS.append(re.compile(r".*"))
    try:
        assert criterion_gate._classify_span("--related") == "allow"
    finally:
        criterion_gate._REFUSE_SPAN_PATTERNS[:] = original


# ---- the identifier:method pairing is asserted as a unit --------------------


def test_all_clean_spec_pairs_each_identifier_with_its_own_method():
    """A run pairing AC1 with AC3's method must not satisfy this — assert the
    exact `<identifier>: <method>` line, not identifier-presence and
    method-presence independently."""
    r = _run(ALL_CLEAN)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "AC1: automated-assertion" in r.stdout
    assert "AC2: design-doc-review" in r.stdout
    assert "AC3: manual-check" in r.stdout


# ---- Critical: control bytes in a refused span must not reach stderr raw ----
# A vault record is team-writable, and a refused span is echoed verbatim into
# the violation message. Three refuse patterns (call syntax, HTTP verb, and
# subscript) place no character restriction on part of their match, so a raw
# ESC byte is legal input. The threat is two-fold: terminal-escape injection
# into a human's terminal, and prompt injection into the operator agent the
# gauntlet skill directs to re-quote the offending span verbatim.


def test_control_bytes_in_a_refused_call_syntax_span_are_neutralized():
    r = _run(CONTROL_BYTE_SPAN)
    assert r.returncode == 1, r.stderr + r.stdout
    assert b"\x1b" not in r.stderr.encode("utf-8", "surrogateescape")
    assert "AC1" in r.stderr
    # the neutralized escape must still be legible as evidence, not dropped
    assert "\\x1b" in r.stderr


def _run_bytes(spec_body: bytes) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GATE)], input=spec_body, capture_output=True)


def test_control_bytes_anywhere_in_the_refusal_output_are_neutralized():
    """Pin the property as a class at the output boundary, not just on the one
    fixture above: no C0/C1 control byte reaches stdout or stderr on any
    refusal path, using raw bytes on the wire rather than a decoded string so
    a raw ESC byte cannot hide from the assertion."""
    r = _run_bytes(CONTROL_BYTE_SPAN.encode("utf-8"))
    assert r.returncode == 1
    control_bytes = bytes(b for b in range(0x00, 0x20) if b not in (0x09, 0x0A, 0x0D))
    for b in control_bytes:
        assert bytes([b]) not in r.stderr, f"raw control byte {b:#04x} leaked into stderr"


# ---- High: the credential scrub must not be defeated by truncate-then-scrub -
# `_snippet` truncates to 48 chars before the credential scrub ever runs, so a
# secret positioned to straddle that boundary survives with only its
# non-matching prefix intact. Every existing credential fixture places its
# secret at the start of the bullet, inside the 48-char window — this fixture
# deliberately straddles it.


def test_credential_straddling_the_snippet_truncation_boundary_is_still_scrubbed():
    r = _run(CREDENTIAL_BOUNDARY_TRUNCATION)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "Rw5Xn3Qp8Bt1Cv6Km2Zy9Ld4Hg7Jf0Ns5Ar3Ei8T" not in r.stderr
    # the truncated-but-unscrubbed partial token must not leak either
    assert "Rw5Xn3Qp8" not in r.stderr


# ---- Medium: unbounded stdin ahead of an eight-agent dispatch ---------------


def test_stdin_over_the_size_cap_refuses_fail_closed_rather_than_certifying_a_partial_document():
    oversized = (
        "## Acceptance Criteria\n\n"
        "- **AC1.** " + ("x" * (criterion_gate._MAX_STDIN_BYTES + 1)) + " *Verified by: automated assertion.*\n"
    )
    r = _run(oversized)
    assert r.returncode == 2, r.stderr + r.stdout
    assert "reason-code: stdin-too-large" in r.stderr
    assert "AC1" not in r.stdout


def test_stdin_at_or_under_the_size_cap_is_unaffected():
    body = _spec_with_span("/craft:slice")
    assert len(body.encode("utf-8")) <= criterion_gate._MAX_STDIN_BYTES
    r = _run(body)
    assert r.returncode == 0, r.stderr + r.stdout


def test_stdin_exactly_at_the_size_cap_still_certifies():
    """The cap is a threshold — pin the boundary itself, not just comfortably
    inside or outside it: a body whose byte length equals the cap exactly
    must not refuse."""
    cap = criterion_gate._MAX_STDIN_BYTES
    prefix = "## Acceptance Criteria\n\n- **AC1.** "
    suffix = " *Verified by: automated assertion.*\n"
    pad = cap - len(prefix.encode("utf-8")) - len(suffix.encode("utf-8"))
    body = prefix + ("x" * pad) + suffix
    assert len(body.encode("utf-8")) == cap
    r = _run(body)
    assert r.returncode == 0, r.stderr + r.stdout


# ---- Low: the credential pattern list must not silently drift from the -----
# ---- shared skill document it was hand-copied from --------------------------

_SHARED_SECURITY_MD = REPO_ROOT / "plugins" / "craft" / "skills" / "_shared" / "security.md"

# A pattern span in the doc's bulleted list always begins with one of these
# regex-only prefixes; every prose example backtick-span in the same lines
# (e.g. `SECRET_KEY=`, `[=:]`) begins with a literal character instead, so
# this discriminates the pattern spans unambiguously without hand-picking
# line offsets into the bullet text.
_PATTERN_PREFIXES = ("(?i)", r"\b", "-----BEGIN", "[a-z]")


def _parse_credential_patterns_from_shared_doc() -> list[str]:
    text = _SHARED_SECURITY_MD.read_text(encoding="utf-8")
    start = text.index("Key-like tokens")
    end = text.index("Prefer over-matching")
    section = text[start:end]
    spans = re.findall(r"`([^`]+)`", section)
    return [s for s in spans if s.startswith(_PATTERN_PREFIXES)]


def _normalize_python_string_literal_escaping(pattern: str) -> str:
    """`\\"` and `"` are equivalent inside a regex (the escape exists only
    because the code's source lives in a double-quoted Python string literal
    and must escape an embedded `"`; the doc's markdown backtick span needs
    no such escaping). Normalize this one syntactic artifact away so the
    comparison is over regex semantics, not which quote character the
    source file happens to use."""
    return pattern.replace('\\"', '"')


def test_credential_pattern_list_matches_the_shared_document_it_was_copied_from():
    doc_patterns = _parse_credential_patterns_from_shared_doc()
    assert doc_patterns, "could not parse any credential patterns out of the shared document"
    code_patterns = [
        _normalize_python_string_literal_escaping(p.pattern)
        for p in criterion_gate._CREDENTIAL_PATTERNS
    ]
    assert doc_patterns == code_patterns


@pytest.mark.parametrize(
    "text,secret",
    [
        ("db is postgres://app:S3cr3tPw@db.internal/prod ok", "S3cr3tPw"),
        ('config {"password": "hunter2"} here', "hunter2"),
        ("ran tool --password hunter2 again", "hunter2"),
        ("the password is hunter2 apparently", "hunter2"),
        ('password = "S3cr3t Pw x" seen', "Pw x"),
        ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
        ("Authorization: Bearer ab12.cd+ef/gh==", "ef/gh"),
        ("config token => hunter2 loaded", "hunter2"),
        ("config password -> hunter2 loaded", "hunter2"),
        ("API_KEY_ID => hunter2", "hunter2"),
        ("secret => 's3 cr3t pw' seen", "cr3t"),
        ("config password => letmeinnow now", "letmeinnow"),
        ("config password" + " " * 20 + "=> letmeinnow now", "letmeinnow"),
        ("config password =>" + " " * 20 + "letmeinnow now", "letmeinnow"),
        ("config password=>letmeinnow now", "letmeinnow"),
        ("map token -> abc123def456", "abc123def456"),
        ("ran --password" + "-" * 800 + " hunter2 again", "hunter2"),
        ("AWS_SECRET_ACCESS_KEY=hunter2 set", "hunter2"),
        ("secret" + "A" * 64 + "=hunter2 set", "hunter2"),
        ('{"api_key_id": "hunter2 more"}', "hunter2"),
        ("bearer " * 7000, "bearer"),
        ("token" * 5000, "token"),
        ("found abcdefgh/Qr5tUvWxYz/ijklmnopqr/stuvw in a file", "Qr5tUvWxYz"),
        ("found abcdefghijklmnopqr/stuvwxyzabcdefghij here", "abcdefghijklmnopqr"),
        ("found abcdefghijklmnopqrstuvwxyzabcdefgh here", "abcdefghijklmnopqrstuvwxyzabcdefgh"),
        ("found abcdefgh/QRSTUVWXYZ/ijklmnopqr/stuvw here", "QRSTUVWXYZ"),
        ("found abcdefghij/klmnopqrst/uvwxYz5AbCdEf here", "uvwxYz5AbCdEf"),
    ],
    ids=[
        "url-userinfo",
        "json-quoted-key",
        "cli-flag",
        "prose-password-is",
        "quoted-spaces",
        "basic",
        "bearer-punct",
        "fat-arrow",
        "thin-arrow",
        "fat-arrow-compound-key",
        "fat-arrow-quoted-value",
        "fat-arrow-letters-only-value",
        "fat-arrow-after-wide-gap",
        "fat-arrow-before-wide-gap",
        "fat-arrow-no-spaces",
        "thin-arrow-unquoted-value-with-digit",
        "cli-flag-after-long-dash-run",
        "aws-compound-key",
        "key-qualifier-at-64-char-bound",
        "json-quoted-compound-key-spaced-value",
        "bearer-repeated-linear",
        "token-repeated-linear",
        "slashed-run-with-a-mixed-case-part",
        "lowercase-run-with-one-slash",
        "lowercase-run-with-no-slash",
        "slashed-run-with-a-capitals-part-before-the-last",
        "slashed-run-whose-last-part-carries-a-digit",
    ],
)
def test_scrub_function_redacts_each_documented_credential_shape(text, secret):
    out = criterion_gate.scrub_credential_shaped(text)
    assert secret not in out
    assert "[redacted]" in out


def test_a_fat_arrow_value_is_redacted_whole_with_the_text_after_it_kept():
    assert criterion_gate.scrub_credential_shaped("config password => letmeinnow now") == "config [redacted] now"


@pytest.mark.parametrize("gap", [0, 1, 8, 9, 40])
def test_a_fat_arrow_never_leaves_its_value_next_to_a_partial_redaction(gap):
    out = criterion_gate.scrub_credential_shaped("token" + " " * gap + "=>" + " " * gap + "hunter")
    assert "hunter" not in out


# A ceiling for catastrophic backtracking, which costs tens of seconds on these rows; growth
# with input length is pinned machine-independently by the n-versus-4n ratio test below.
SCRUB_TIME_BOUND_SECONDS = 10.0


def _best_time(pattern, text, repeats=3):
    best = float("inf")
    for _ in range(repeats):
        started = time.perf_counter()
        pattern.sub("[redacted]", text)
        best = min(best, time.perf_counter() - started)
    return best


@pytest.mark.parametrize(
    "unit,tail",
    [
        ("token", ""),
        ("--token-", ""),
        ("token->", ""),
        ("token => ", ""),
        ("api_key", ""),
        ("--a", "password"),
        ("token" + " " * 12 + "=>" + " " * 12, ""),
        ("token =>", " "),
    ],
)
@pytest.mark.parametrize("which", ["arrow", "key-like", "flag"])
@pytest.mark.benchmark
def test_the_key_like_arrow_and_flag_patterns_scale_linearly_in_the_input_length(which, unit, tail):
    pattern = {
        "arrow": criterion_gate._CREDENTIAL_PATTERNS[0],
        "key-like": criterion_gate._CREDENTIAL_PATTERNS[1],
        "flag": next(p for p in criterion_gate._CREDENTIAL_PATTERNS if p.pattern.startswith("(?i)(?<!-)--")),
    }[which]
    n = 1500
    small = max(_best_time(pattern, unit * n + tail), 0.002)
    large = _best_time(pattern, unit * 4 * n + tail)
    assert large / small < 8


PAT_HEAD = "11ABCDEFG0A1b2C3d4E5f6"
PAT_TAIL = ("A1b2C3d4E5" * 6)[:59]
BODY_36 = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


VENDOR_TOKENS = {
    "anthropic": "sk-ant-" + "api03-Zq7Kd2Lm9Xv4Bn8R-t3Yw6Pc1Hs5Ja0Fg_Uv",
    "openai": "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0",
    "openai-project": "sk-proj-" + "Zq7Kd2Lm9Xv4Bn8R_t3Yw6Pc1Hs5Ja0Fg-Uv",
    "github-fine-grained": "github_pat_" + PAT_HEAD + "_" + PAT_TAIL,
    "github-server": "gh" + "s_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "github-user": "gh" + "u_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "github-refresh": "gh" + "r_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "npm": "npm_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "slack-app": "xapp-" + "1-A0123BCDE45-1234567890123-abcdef0123456789abcdef",
    "stripe-restricted": "rk_" + "live_a1b2c3d4e5f6",
    "jwt": "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQ",
    "openai-exactly-32": "sk-" + "A1b2C3d4" * 4,
    "jwt-unsigned": "eyJhbGciOiJIUzI1NiJ9" + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0.",
    "stripe-secret-test": "sk_" + "test_4eC39HqLyjWDarjtT1zdp7dc",
    "stripe-restricted-test": "rk_" + "test_4eC39HqLyjWDarjtT1zdp7dc",
    "stripe-webhook": "whsec_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4",
    "slack-refresh": "xoxe-" + "1-A1b2C3d4E5f6G7h8I9j0K1l2M3n4",
    "slack-refresh-wrapping-user-token": "xoxe." + "xoxp-1-A1b2C3d4E5f6G7h8I9j0K1l2M3n4",
    "aws-temporary-key-id": "ASIA" + "IOSFODNN7EXAMPLE",
}


@pytest.mark.parametrize("token", VENDOR_TOKENS.values(), ids=list(VENDOR_TOKENS))
def test_scrub_function_redacts_the_whole_of_each_vendor_prefixed_token(token):
    assert criterion_gate.scrub_credential_shaped(f"found {token} in the log") == "found [redacted] in the log"


@pytest.mark.parametrize(
    "text",
    [
        "pip install sk-learn for the model",
        "ask-the-team-about-the-long-running-migration-plan",
        "sk-" + "a" * 31,
        "network_live_feed",
        "dark_live_mode",
        "task_live_status",
        "github_pat_scopes_are_checked_per_installation",
        "tests/github_pat_parsing_and_validation_rules.py",
        "tests/test_x.py::test_matrix_refuses_a_missing_section_and_each_malformed_table_with_its_own_code",
        "asia-pacific-region-routing-table",
        "AsiaPacificRegionsEU",
        "sk_test_runner",
        "whsec_rotation_is_documented_in_the_runbook",
        "xoxe-notes-for-the-team",
    ],
    ids=[
        "sk-learn",
        "ask-prefix-hyphenated",
        "sk-one-short-of-long-enough",
        "live-feed",
        "live-mode",
        "live-status",
        "github-pat-prose",
        "github-pat-path",
        "long-snake-case-node",
        "asia-prefix-hyphenated",
        "asia-prefix-mixed-case",
        "stripe-test-prefix-short",
        "whsec-prose",
        "xoxe-prose",
    ],
)
def test_scrub_function_leaves_look_alikes_of_vendor_tokens_unchanged(text):
    assert criterion_gate.scrub_credential_shaped(text) == text


NEAR_LENGTH = [
    "github_pat_" + PAT_HEAD + "_" + PAT_TAIL[:-1],
    "ghs_" + BODY_36[:-1],
    "ghu_" + BODY_36[:-1],
    "ghr_" + BODY_36[:-1],
    "npm_" + BODY_36[:-1],
    "ASIA" + "IOSFODNN7EXAMPL",
    "whsec_" + "A1b2C3d4E5f6G7h8I9j0K1l",
    "sk_" + "test_A1b2C3d4E5f6G7h",
    "xoxe-" + "1-A1b2C3d4E5f6G7h8I",
]


@pytest.mark.parametrize(
    "text",
    NEAR_LENGTH,
    ids=[
        "github-pat-tail-58",
        "ghs-35",
        "ghu-35",
        "ghr-35",
        "npm-35",
        "asia-15",
        "whsec-23",
        "stripe-test-15",
        "xoxe-19",
    ],
)
def test_scrub_function_leaves_a_token_one_character_short_of_its_vendor_length_unchanged(text):
    assert criterion_gate.scrub_credential_shaped(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "Handle the empty export case",
        "the basic usage of the token bucket",
        "see https://example.com/a:b/c for docs",
        "the token bucket maps input -> output and the secret store maps key => value",
        "tokens and secrets are rotated quarterly; the password policy -> see the runbook",
        "tests/test_x.py::test_token_refresh[expired -> renewed]",
        "tests/test_x.py::test_scrub[token-arrow-password-rows]",
        "a.very.long.dotted.identifier.naming.the.token.handler.module.for.the.service-and-its-long-hyphenated-suffix",
        "ran --long-hyphenated-flag-name-without-a-keyword value",
        "ran --password" + "-" * 400000,
        "--a" * 16000 + "password",
        "--token-" * 3500,
        "api_key" * 7000,
        "password " * 6000,
        "authorization:" * 3500,
        "def get_token -> str",
        "the token -> session mapping",
        "rename refresh_token -> access_token",
        "the token -> v2 alias",
        "the slice changes tools/craft/plugins/craft/scripts/run_engine.py where F9 sits",
        "it touches apps/web/src/components/dashboard/viewer and its tests",
        "the slice changes tools/docket/plugins/docket/skills/docket/SKILL.md where F10 sits",
        "it touches apps/web/src/components/dashboard/DashboardViewer.tsx and its tests",
    ],
    ids=[
        "empty-export",
        "token-bucket",
        "url-with-colon",
        "arrows-in-prose",
        "tokens-and-secrets-talk",
        "node-id-with-arrow",
        "node-id-keywords",
        "long-dotted-identifier",
        "flag-without-keyword",
        "flag-then-long-dash-run-no-value",
        "repeated-flag-starts-keyword-last",
        "flag-token-repeated",
        "api-key-repeated",
        "password-word-repeated",
        "authorization-colon-repeated",
        "type-annotation-arrow",
        "keyword-arrow-prose-word",
        "rename-arrow-identifier",
        "arrow-value-too-short-to-be-a-credential",
        "repository-path",
        "lowercase-path-without-extension",
        "path-ending-in-a-capitalised-file-name",
        "path-ending-in-a-mixed-case-file-name",
    ],
)
def test_scrub_function_leaves_ordinary_prose_unchanged(text):
    started = time.perf_counter()
    out = criterion_gate.scrub_credential_shaped(text)
    elapsed = time.perf_counter() - started
    assert elapsed < SCRUB_TIME_BOUND_SECONDS
    assert out == text


# ---- --ready: every criterion that is not set aside states a class --------

_READY = "--ready"


def _run_args(spec_body: str, *args: str, env=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GATE), *args], input=spec_body, capture_output=True, text=True, env=env
    )


_GAP_MEANS = "**Means:** an instrument that reads the banner colour\n"


def _gap_world(tmp_path):
    """A lore with a `trailhead` vault holding gap tasks in each state, and the
    environment a spawned gate needs to reach it."""
    runner = LoreRunner(tmp_path, vaults=("trailhead", "other"))
    for title, status, labels, body in (
        ("Run the eval from a build session", "open", ["craft/gap=true"], _GAP_MEANS),
        ("Gap done", "done", ["craft/gap=true"], _GAP_MEANS),
        ("Gap dropped", "dropped", ["craft/gap=true"], _GAP_MEANS),
        ("Plain task", "open", [], "no means\n"),
    ):
        argv = ["record", "create", "--kind", "task", "--title", title, "--status", status,
                "--vault", "trailhead"]
        for label in labels:
            argv += ["--label", label]
        assert runner(argv, body).returncode == 0
    return runner, seam_env(runner, tmp_path)


def _bullet(identifier: str, text: str, trailer: str = "manual check", qualifier: str = "") -> str:
    return f"- **{identifier}.** {text}\n  *Verified by: {trailer}.* {qualifier}".rstrip()


def _spec(criteria: list[str], approvals: list[str] | None = None, waiting: str = "") -> str:
    body = "# Fixture\n\n## Acceptance Criteria\n\n" + "\n".join(criteria) + "\n"
    if waiting:
        body += "\n## Waiting\n\n" + waiting + "\n"
    if approvals is not None:
        body += "\n## Human-only approvals\n\n" + "\n".join(approvals) + "\n"
    return body


def _fp_of(spec_body: str, identifier: str) -> str:
    import covers_gate

    for found, text in covers_gate.parse_criteria_with_text(spec_body):
        if found == identifier:
            return criterion_gate.fingerprint(text)
    raise AssertionError(f"{identifier} not in spec")


def _approval(identifier: str, fingerprint: str) -> str:
    return f"- **{identifier}** — approved — {fingerprint}"


def _refusals(stderr: str) -> dict[str, str]:
    prefix = "criterion-gate: ready-refusal: "
    out: dict[str, str] = {}
    for line in stderr.splitlines():
        if line.startswith(prefix):
            identifier, _, rest = line[len(prefix):].partition(" ")
            out[identifier.rstrip(":")] = rest
    return out


_STOPGAP_OK = "*Stopgap: trailhead/task/run-the-eval-from-a-build-session.*"
_HUMAN_OK = "*Human-only: seeing the banner colour — no instrument reads colour as a person does.*"


def test_bare_manual_check_fails_ready_naming_it_the_missing_class_and_the_fix():
    body = _spec([_bullet("AC1", "The operator sees the banner.")])
    default = _run_args(body)
    ready = _run_args(body, _READY)
    assert default.returncode == 0, default.stderr
    assert ready.returncode == 1, ready.stderr + ready.stdout
    line = _refusals(ready.stderr)["AC1"]
    assert f"[{criterion_gate.READY_NO_CLASS}]" in line
    assert "Stopgap" in line and "Human-only" in line


_FAULT_CASES = {
    "stopgap-no-link": (
        _bullet("AC1", "Check one.", qualifier="*Stopgap: .*"),
        None,
        criterion_gate.READY_STOPGAP_NO_LINK,
    ),
    "stopgap-path-traversal": (
        _bullet("AC1", "Check one.", qualifier="*Stopgap: ../task/x.*"),
        None,
        criterion_gate.READY_STOPGAP_BAD_LINK,
    ),
    "stopgap-name-traversal": (
        _bullet("AC1", "Check one.", qualifier="*Stopgap: trailhead/task/../x.*"),
        None,
        criterion_gate.READY_STOPGAP_BAD_LINK,
    ),
    "stopgap-leading-dash": (
        _bullet("AC1", "Check one.", qualifier="*Stopgap: -v/task/x.*"),
        None,
        criterion_gate.READY_STOPGAP_BAD_LINK,
    ),
    "stopgap-no-task-segment": (
        _bullet("AC1", "Check one.", qualifier="*Stopgap: trailhead/x.*"),
        None,
        criterion_gate.READY_STOPGAP_BAD_LINK,
    ),
    "two-classes": (
        _bullet("AC1", "Check one.", qualifier=_STOPGAP_OK + " " + _HUMAN_OK),
        None,
        criterion_gate.READY_TWO_CLASSES,
    ),
    "human-only-empty-sense": (
        _bullet("AC1", "Check one.", qualifier="*Human-only:  — nothing stands in.*"),
        None,
        criterion_gate.READY_HUMAN_ONLY_NO_SENSE,
    ),
    "human-only-no-approval": (
        _bullet("AC1", "Check one.", qualifier=_HUMAN_OK),
        [],
        criterion_gate.READY_HUMAN_ONLY_UNAPPROVED,
    ),
    "human-only-no-approvals-section": (
        _bullet("AC1", "Check one.", qualifier=_HUMAN_OK),
        None,
        criterion_gate.READY_HUMAN_ONLY_UNAPPROVED,
    ),
}


@pytest.mark.parametrize("case", sorted(_FAULT_CASES))
def test_ready_refuses_each_class_fault_naming_only_its_own_condition(case):
    criterion, approvals, code = _FAULT_CASES[case]
    r = _run_args(_spec([criterion], approvals), _READY)
    assert r.returncode == 1, r.stderr + r.stdout
    line = _refusals(r.stderr)["AC1"]
    assert f"[{code}]" in line
    for other in criterion_gate.READY_REASON_CODES - {code}:
        assert f"[{other}]" not in line


def test_ready_refuses_an_approval_made_for_the_old_wording():
    old = _spec([_bullet("AC1", "The banner is blue.", qualifier=_HUMAN_OK)], [])
    new = _spec(
        [_bullet("AC1", "The banner is green.", qualifier=_HUMAN_OK)],
        [_approval("AC1", _fp_of(old, "AC1"))],
    )
    r = _run_args(new, _READY)
    assert r.returncode == 1, r.stderr + r.stdout
    assert f"[{criterion_gate.READY_HUMAN_ONLY_STALE}]" in _refusals(r.stderr)["AC1"]


def test_ready_refuses_an_approval_made_for_a_different_sense():
    other = "*Human-only: hearing the chime — no instrument hears as a person does.*"
    old = _spec([_bullet("AC1", "Check one.", qualifier=other)], [])
    new = _spec(
        [_bullet("AC1", "Check one.", qualifier=_HUMAN_OK)],
        [_approval("AC1", _fp_of(old, "AC1"))],
    )
    r = _run_args(new, _READY)
    assert r.returncode == 1, r.stderr + r.stdout
    assert f"[{criterion_gate.READY_HUMAN_ONLY_STALE}]" in _refusals(r.stderr)["AC1"]


def test_ready_certifies_each_class_and_reports_it(tmp_path):
    _runner, env = _gap_world(tmp_path)
    criteria = [
        _bullet("AC1", "Machine one.", trailer="automated assertion"),
        _bullet("AC2", "Stopgap one.", qualifier=_STOPGAP_OK),
        _bullet("AC3", "Human one.", qualifier=_HUMAN_OK),
    ]
    body = _spec(criteria, [_approval("AC3", _fp_of(_spec(criteria, []), "AC3"))])
    r = _run_args(body, _READY, env=env)
    assert r.returncode == 0, r.stderr + r.stdout
    out = r.stdout.splitlines()
    assert "AC1: automated-assertion [machine-verified]" in out
    assert "AC2: manual-check [stopgap trailhead/task/run-the-eval-from-a-build-session]" in out
    assert "AC3: manual-check [human-only]" in out


@pytest.mark.parametrize(
    "trailer,text",
    [
        ("automated assertion", "A behaviour a test pins."),
        ("design doc review", "A design a reviewer reads."),
        ("automated assertion", "An eval case pins that the session asks first."),
    ],
    ids=["automated-assertion", "design-doc-review", "eval-pinned"],
)
def test_machine_verified_criteria_need_no_qualifier(trailer, text):
    r = _run_args(_spec([_bullet("AC1", text, trailer=trailer)]), _READY)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "[machine-verified]" in r.stdout


def test_set_aside_criterion_needs_no_class_but_loses_the_exemption_without_its_entry():
    with_entry = _fixture("crit_class_set_aside.md")
    without_entry = with_entry.split("## Waiting")[0]
    released = with_entry + "  - 2026-11-09 released: the account arrived\n"
    assert _run_args(with_entry, _READY).returncode == 0
    for body in (without_entry, released):
        r = _run_args(body, _READY)
        assert r.returncode == 1, r.stderr + r.stdout
        assert f"[{criterion_gate.READY_NO_CLASS}]" in _refusals(r.stderr)["AC1"]


def test_a_spec_with_three_faulty_criteria_names_all_three_in_one_run():
    r = _run_args(_fixture("crit_class_three_faults.md"), _READY)
    assert r.returncode == 1, r.stderr + r.stdout
    assert sorted(_refusals(r.stderr)) == ["AC1", "AC2", "AC3"]


@pytest.mark.parametrize(
    "sense,leaked,shown",
    [
        ("reading token=abcd1234efgh5678ijkl", "abcd1234efgh5678ijkl", "[redacted]"),
        ("seeing the \x1b[31mred banner", "\x1b", "\\x1b"),
    ],
    ids=["credential-shaped", "control-character"],
)
def test_refusal_scrubs_and_neutralizes_the_sense_text(sense, leaked, shown):
    qualifier = f"*Human-only: {sense} — nothing stands in.*"
    r = _run_args(_spec([_bullet("AC1", "Check one.", qualifier=qualifier)], []), _READY)
    assert r.returncode == 1, r.stderr + r.stdout
    assert leaked not in r.stderr
    assert shown in r.stderr


def test_an_approval_for_an_undeclared_criterion_is_flagged():
    criteria = [_bullet("AC1", "Machine one.", trailer="automated assertion")]
    assert _run_args(_spec(criteria, []), _READY).returncode == 0
    r = _run_args(_spec(criteria, [_approval("AC9", "0" * 64)]), _READY)
    assert r.returncode == 1, r.stderr + r.stdout
    assert f"[{criterion_gate.READY_APPROVAL_UNDECLARED}]" in _refusals(r.stderr)["AC9"]


@pytest.mark.parametrize(
    "approvals",
    [["- AC1 approved"], [_approval("AC1", "0" * 64), _approval("AC1", "1" * 64)]],
    ids=["unreadable-line", "criterion-approved-twice"],
)
def test_ready_refuses_an_unreadable_approvals_section(approvals):
    body = _spec([_bullet("AC1", "Machine one.", trailer="automated assertion")], approvals)
    r = _run_args(body, _READY)
    assert r.returncode == 1, r.stderr + r.stdout
    assert f"[{criterion_gate.READY_APPROVAL_MALFORMED}]" in r.stderr


def test_ready_cannot_certify_when_the_waiting_section_is_unreadable():
    body = _spec(
        [_bullet("AC1", "Machine one.", trailer="automated assertion")],
        waiting="not an entry",
    )
    r = _run_args(body, _READY)
    assert r.returncode == 2, r.stderr + r.stdout
    assert f"reason-code: {criterion_gate.READY_WAITING_UNREADABLE}" in r.stderr
    assert _run_args(body).returncode == 0


def test_ready_exposes_the_stopgap_links_it_certified():
    body = _spec(
        [
            _bullet("AC1", "Machine one.", trailer="automated assertion"),
            _bullet("AC2", "Stopgap one.", qualifier=_STOPGAP_OK),
            _bullet("AC3", "Stopgap two.", qualifier="*Stopgap: other/task/watch-sentry.*"),
        ]
    )
    result = criterion_gate.certify_ready(body)
    assert result.refusals == ()
    assert result.stopgaps == (
        ("AC2", "trailhead", "run-the-eval-from-a-build-session"),
        ("AC3", "other", "watch-sentry"),
    )


_FP_BASE = "- **AC1.** The banner is blue, so a person can see it.\n  *Verified by: manual check.*"


@pytest.mark.parametrize(
    "variant",
    [
        _FP_BASE.replace("blue", "green"),
        _FP_BASE.replace("see it.", "see it!"),
        _FP_BASE.replace("manual check", "design doc review"),
        _FP_BASE.replace("see it", "read it"),
    ],
    ids=["word", "punctuation", "trailer", "why-clause"],
)
def test_fingerprint_changes_when_one_word_of_the_criterion_changes(variant):
    assert criterion_gate.fingerprint(variant) != criterion_gate.fingerprint(_FP_BASE)


@pytest.mark.parametrize(
    "variant",
    [
        _FP_BASE.replace("blue, so", "blue,\n  so"),
        "-   **AC1.**  The banner is blue, so a person can see it.   \n\n  *Verified by: manual check.*",
        _FP_BASE.replace("a person", "a\xa0person"),
    ],
    ids=["reflow", "extra-whitespace", "non-breaking-space"],
)
def test_fingerprint_is_stable_under_whitespace_reflow(variant):
    assert criterion_gate.fingerprint(variant) == criterion_gate.fingerprint(_FP_BASE)


def test_default_readers_still_read_a_spec_carrying_the_new_tags_and_approvals():
    import covers_gate
    import waiting

    tagged = _fixture("crit_class_tags_and_approvals.md")
    plain = (
        tagged.replace(" *Stopgap: trailhead/task/run-the-eval-from-a-build-session.*", "")
        .split("## Human-only approvals")[0]
        .replace(
            " *Human-only: seeing the banner colour — no instrument reads colour as a person does.*",
            "",
        )
    )
    candidate = SCRIPTS / "candidate_set.py"

    def candidates(body: str) -> str:
        return subprocess.run(
            [sys.executable, str(candidate)], input=body, capture_output=True, text=True
        ).stdout

    default = _run_args(tagged)
    assert default.returncode == 0, default.stderr
    assert default.stdout.splitlines() == [
        "AC1: automated-assertion",
        "AC2: manual-check",
        "AC3: manual-check",
    ]
    assert candidates(tagged) == candidates(plain) != ""
    assert covers_gate.parse_criteria(tagged) == covers_gate.parse_criteria(plain)
    assert [e.key for e in waiting.parse_waiting(tagged)] == [("AC2", "first")]


# ---- --ready: a stopgap's gap task must be a live gap task -------------------


def _stopgap_spec(link: str) -> str:
    return _spec([_bullet("AC1", "Stopgap one.", qualifier=f"*Stopgap: {link}.*")])


@pytest.mark.parametrize(
    "link,code,says",
    [
        ("trailhead/task/no-such-task", criterion_gate.READY_GAP_TASK_MISSING, "does not exist"),
        ("trailhead/task/gap-dropped", criterion_gate.READY_GAP_TASK_DROPPED, "dropped"),
        ("trailhead/task/gap-done", criterion_gate.READY_GAP_TASK_DONE, "the means now exists"),
        ("trailhead/task/plain-task", criterion_gate.READY_GAP_TASK_NOT_A_GAP_TASK, "fix the task record"),
    ],
    ids=["missing", "dropped", "done", "not-a-gap-task"],
)
def test_ready_refuses_a_stopgap_whose_gap_task_is_not_live_with_its_own_condition(tmp_path, link, code, says):
    _runner, env = _gap_world(tmp_path)
    r = _run_args(_stopgap_spec(link), _READY, env=env)
    assert r.returncode == 1, r.stderr + r.stdout
    line = _refusals(r.stderr)["AC1"]
    assert f"[{code}]" in line and says in line
    assert [c for c in criterion_gate.READY_REASON_CODES if f"[{c}]" in line] == [code]


def test_the_done_refusal_says_rewording_to_an_automated_assertion_clears_it(tmp_path):
    _runner, env = _gap_world(tmp_path)
    line = _refusals(_run_args(_stopgap_spec("trailhead/task/gap-done"), _READY, env=env).stderr)["AC1"]
    assert "automated assertion" in line and "reword" in line


def test_ready_cannot_check_a_stopgap_in_an_unreadable_vault_and_exits_2(tmp_path):
    runner, env = _gap_world(tmp_path)
    shutil.rmtree(runner.vault_path("trailhead"))
    r = _run_args(_stopgap_spec("trailhead/task/run-the-eval-from-a-build-session"), _READY, env=env)
    assert r.returncode == 2, r.stderr + r.stdout
    line = _refusals(r.stderr)["AC1"]
    assert f"[{criterion_gate.READY_GAP_TASK_UNREADABLE}]" in line and "retry once the vault is readable" in line
    for wrong in (
        criterion_gate.READY_GAP_TASK_MISSING,
        criterion_gate.READY_GAP_TASK_DONE,
        criterion_gate.READY_GAP_TASK_DROPPED,
    ):
        assert f"[{wrong}]" not in line


def test_a_stopgap_in_a_vault_not_configured_on_this_host_cannot_be_checked(tmp_path):
    _runner, env = _gap_world(tmp_path)
    r = _run_args(_stopgap_spec("elsewhere/task/some-gap"), _READY, env=env)
    assert r.returncode == 2, r.stderr + r.stdout
    assert f"[{criterion_gate.READY_GAP_TASK_UNREADABLE}]" in _refusals(r.stderr)["AC1"]


def test_ready_names_every_non_live_stopgap_in_one_run(tmp_path):
    _runner, env = _gap_world(tmp_path)
    body = _spec(
        [
            _bullet("AC1", "Live.", qualifier="*Stopgap: trailhead/task/run-the-eval-from-a-build-session.*"),
            _bullet("AC2", "Dropped.", qualifier="*Stopgap: trailhead/task/gap-dropped.*"),
            _bullet("AC3", "Done.", qualifier="*Stopgap: trailhead/task/gap-done.*"),
        ]
    )
    r = _run_args(body, _READY, env=env)
    assert r.returncode == 1, r.stderr + r.stdout
    assert sorted(_refusals(r.stderr)) == ["AC2", "AC3"]


def test_a_spec_of_one_stopgap_one_approved_human_only_and_one_set_aside_criterion_passes_ready(tmp_path):
    _runner, env = _gap_world(tmp_path)
    criteria = [
        _bullet("AC1", "Stopgap one.", qualifier=_STOPGAP_OK),
        _bullet("AC2", "Human one.", qualifier=_HUMAN_OK),
        _bullet("AC3", "Waits on an account."),
    ]
    waiting_entry = "- **AC3.** set aside\n  - waits on: the vendor account\n  - 2026-11-03 waiting: waits for it"
    body = _spec(criteria, [], waiting=waiting_entry)
    body = _spec(criteria, [_approval("AC2", _fp_of(body, "AC2"))], waiting=waiting_entry)
    r = _run_args(body, _READY, env=env)
    assert r.returncode == 0, r.stderr + r.stdout
    assert r.stdout.splitlines() == [
        "AC1: manual-check [stopgap trailhead/task/run-the-eval-from-a-build-session]",
        "AC2: manual-check [human-only]",
        "AC3: manual-check [set-aside]",
    ]


def test_default_mode_never_looks_a_stopgap_up(tmp_path):
    runner, env = _gap_world(tmp_path)
    shutil.rmtree(runner.vault_path("trailhead"))
    assert _run_args(_stopgap_spec("trailhead/task/gap-done"), env=env).returncode == 0


LONG_PATH = "tools/craft/plugins/craft/scripts/plan_apply.py"
TOKEN_SEGMENT = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0"


@pytest.mark.parametrize(
    "text, kept",
    [
        (
            f"**Files:** {LONG_PATH}, tools/craft/tests/test_plan_steps.py",
            [LONG_PATH, "tools/craft/tests/test_plan_steps.py"],
        ),
        (f"Delivers the change in {LONG_PATH} and nothing else.", [LONG_PATH]),
        (
            "Read tools/craft/plugins/craft/skills/plan/SKILL.md first",
            ["tools/craft/plugins/craft/skills/plan/SKILL.md"],
        ),
    ],
    ids=["a-files-line", "a-sentence", "a-skill-file-with-capitals-in-its-name"],
)
def test_a_long_real_path_survives_the_path_keeping_scrub(text, kept):
    out = gate_plumbing.safe_keeping_paths(text)

    assert out == text and all(path in out for path in kept)


@pytest.mark.parametrize(
    "text, secret",
    [(f"tools/craft/{TOKEN_SEGMENT}/thing.py", TOKEN_SEGMENT), (f"see {TOKEN_SEGMENT}", TOKEN_SEGMENT),
     (f"key sk_live_{TOKEN_SEGMENT} in tools/craft/thing.py", TOKEN_SEGMENT),
     ("tools/AKIAABCDEFGHIJKLMNOP/thing.py", "AKIAABCDEFGHIJKLMNOP")],
    ids=["a-token-shaped-segment-in-a-path", "a-plain-token-with-no-slash", "a-token-beside-a-path",
        "a-short-key-shaped-segment-in-a-kept-path"],
)
def test_the_path_keeping_scrub_still_redacts_a_token_shaped_value(text, secret):
    out = gate_plumbing.safe_keeping_paths(text)

    assert secret not in out and "[redacted]" in out


def test_the_path_keeping_scrub_neutralizes_control_characters_in_a_path():
    assert "\x1b" not in gate_plumbing.safe_keeping_paths("tools/craft/a\x1bb.py")


def test_a_path_with_a_segment_over_the_bound_is_scrubbed_whole_exactly_as_safe_does():
    text = f"edit tools/craft/{TOKEN_SEGMENT}/thing.py today"

    assert gate_plumbing.safe_keeping_paths(text) == gate_plumbing.safe(text)


@pytest.mark.parametrize(
    "text",
    [
        "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        "config/password: hunter2",
        "x/Bearer abc",
        "x/bearer abc",
        "a/b zpath9z",
        "a/b zpath0z",
        "password = config/x.py",
        "config/secret-key: hunter2",
        "config/password hunter2",
        "see a/b and zpath1z",
        "config/sk_live_abcdefghijklmnop",
        "config/xoxb-12345-67890-abcdef",
        "sk_live_abcdefghijklmnop",
        "password = tools/a/b.py src/c/d.py",
        "token -> ab12/cd34",
        "token -> abcdef1234567890/1234567890abcdef",
    ],
    ids=[
        "slash-only-base64-secret",
        "keyword-after-a-path-and-colon",
        "bearer-after-a-path",
        "lowercase-bearer-after-a-path",
        "text-that-looks-like-a-placeholder-9",
        "text-that-looks-like-a-placeholder-0",
        "a-path-as-the-value-of-a-key",
        "a-secret-key-name-with-a-colon",
        "a-keyword-as-the-last-segment",
        "a-placeholder-lookalike-beyond-the-paths",
        "a-key-shaped-last-segment",
        "a-chat-token-shaped-last-segment",
        "a-key-shaped-word-with-no-slash",
        "a-path-redacted-as-a-value-before-a-path-that-is-kept",
        "a-short-path-after-an-arrow-and-a-key-name",
        "a-long-hex-path-after-an-arrow-and-a-key-name",
    ],
)
def test_the_path_keeping_scrub_returns_exactly_what_safe_returns_for_text_that_is_not_a_plain_path(text):
    assert gate_plumbing.safe_keeping_paths(text) == gate_plumbing.safe(text)


def test_a_token_shaped_segment_inside_an_otherwise_lowercase_path_is_redacted_with_its_neighbours_kept():
    long_lowercase = "abcde12345" * 4
    text = f"edit tools/craft/{long_lowercase}/thing.py and tools/craft/scripts/other.py"

    out = gate_plumbing.safe_keeping_paths(text)

    assert long_lowercase not in out and out.endswith("and tools/craft/scripts/other.py")


def test_a_token_equal_to_the_scrubs_own_stand_in_word_does_not_cost_a_real_path_its_place():
    text = f"{LONG_PATH} x0x0x0x0"

    assert gate_plumbing.safe_keeping_paths(text) == text
