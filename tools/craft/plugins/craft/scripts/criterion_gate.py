#!/usr/bin/env python3
"""Criterion content gate — certifies that every criterion under a spec's
`## Acceptance Criteria` heading names no implementation identifier (AC3)
and declares exactly one sanctioned verification method (AC4), BEFORE the
spec advances past the gauntlet.

Usage:
    lore record show spec/<name> | criterion_gate.py [--ready]

The spec body arrives on stdin; there is no flag — this gate derives its
answer from the document alone, the same convention `candidate_set.py` uses.

The criterion walk is `covers_gate.parse_criteria_with_text` — the sibling
accessor to `parse_criteria`, sharing its exact heading anchor, its fence-
and-HTML-comment masking, and its `###`-skip / nested-sub-bullet-skip rules.
This gate never re-derives that walk from the masking primitives; two gates
reading the same document must not be able to disagree about what a
criterion is. The sanctioned method vocabulary is
`observation_gate._SANCTIONED_METHODS`, imported rather than redeclared —
two gates naming the same three methods must not be able to disagree about
what they are.

AC3 classification is inline-code-span-scoped, allow-list first, then
refuse-list, and anything matching neither is allowed (precision over
recall — a path written without backticks is a false negative this gate
accepts):

    Allowed (product surface): slash-commands, CLI flags, CLI subcommands,
    record field labels (`**Covers:**`), section headings (`## Slices`).

    Refused (code location): a path carrying a file extension, a
    `path:line` reference, call syntax `name(...)`, an HTTP verb followed by
    a path, and a symbol or attribute-access name — snake_case, CamelCase
    (genuine case alternation only — an all-caps token like `DELETE`
    certifies), dotted, `::`-joined, or subscripted.

Credential scrub: the key-like and arrow patterns match a keyword plus at
most 64 qualifier characters before the separator, which keeps the scrub
linear on adversarial repeated keywords; a longer compound key name is not
matched by those two patterns.

AC4's trailer (`*Verified by: <method>.*`) is normalized — whitespace
collapsed to hyphens — before comparison against the shared vocabulary, so
`automated assertion` and `automated-assertion` both certify. A trailer
naming zero or more than one method, or an unsanctioned token, refuses.

Every failing criterion is named in one pass — never fail-fast on the
first — and an offending span that looks credential-shaped (the same
pattern family `_shared/security.md`'s credential-pattern scrub guards)
is redacted before it is echoed into the refusal text.

Ready mode (`--ready`): the gate additionally certifies, from the document
alone, that every criterion not set aside states a class (`certify_ready`
makes no lore call). A
manual check states one of two qualifiers beside its one trailer:

    *Stopgap: <vault>/task/<name>.*
    *Human-only: <sense or act> — <why no instrument can stand in>.*

Automated assertion and design doc review (an eval-pinned criterion is an
automated assertion) are machine-verified and need no qualifier. A
human-only criterion needs a line `- **ACn** — approved — <fingerprint>` in
`## Human-only approvals`, the fingerprint being `fingerprint()` of the
criterion's current bullet text, so rewording the criterion or its sense
voids the approval. A criterion with a set-aside entry in `## Waiting` whose
latest status is `waiting` (read only through `waiting.parse_waiting`) needs
no class. Each refusal is one `ready-refusal:` line per criterion naming the
criterion, a bracketed `READY_*` reason code and what would clear it; an
approval line for a criterion the spec does not declare is flagged too.
`certify_ready` returns the refusals and the stopgap links it certified. An
unreadable `## Waiting` section or a duplicate approvals heading exits 2.
Each certified stopgap link is then read through `gap_task.status` (the only lore
calls, made by `check_gap_tasks` through an injectable runner): a gap task that is
missing, dropped, done, or not a gap task is one more refusal naming its own
condition, and a link that could not be checked (unreadable or unconfigured vault,
lore failure) is a refusal that makes the run exit 2, never read as missing, done or
dropped. Default mode is unaffected by every one of these and never calls lore.

Exit codes:
    0  certified — every criterion carries no refused span and exactly one
       sanctioned method; stdout prints one `<identifier>: <method>` line
       per criterion.
    1  integrity violation — a refused code-location span, a missing or
       malformed verification trailer, or (in a section that declares at
       least one identifier) a bullet carrying none — prints a `reason:`
       line naming every fault found, not just the first.
    2  could not certify — fail-closed: empty stdin
       (`reason-code: empty-stdin`), stdin over the 256 KiB size cap
       (`reason-code: stdin-too-large` — never a silent truncation that
       certifies a partial document), non-UTF-8 stdin
       (`reason-code: non-utf8-stdin`), no `## Acceptance Criteria` heading,
       a spec declaring zero criterion identifiers under that heading — the
       legacy carve-out (`reason-code: zero-criterion-identifiers`), a
       second unmasked heading
       (`reason-code: duplicate-acceptance-criteria-heading` — inherited
       from the shared parser), or the document ending inside an open
       fenced code block or an open HTML comment
       (`reason-code: unterminated-masked-region`). NEVER exits 0 when it
       could not actually certify.
"""

from __future__ import annotations

import hashlib
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import covers_gate  # noqa: E402
import gap_task  # noqa: E402
import markdown_section  # noqa: E402
import waiting  # noqa: E402
from observation_gate import (  # noqa: E402
    _SANCTIONED_METHODS,
    _ends_inside_masked_region,
    _is_meaningfully_nonempty,
)

_AC_HEADING = "## Acceptance Criteria"
_ZERO_CRITERIA_REASON_CODE = "zero-criterion-identifiers"
_UNTERMINATED_MASKED_REGION_REASON_CODE = "unterminated-masked-region"
_EMPTY_STDIN_REASON_CODE = "empty-stdin"
_NON_UTF8_STDIN_REASON_CODE = "non-utf8-stdin"
_STDIN_TOO_LARGE_REASON_CODE = "stdin-too-large"

READY_FLAG = "--ready"
READY_NO_CLASS = "ready-no-class"
READY_STOPGAP_NO_LINK = "ready-stopgap-no-link"
READY_STOPGAP_BAD_LINK = "ready-stopgap-malformed-link"
READY_TWO_CLASSES = "ready-two-classes"
READY_HUMAN_ONLY_NO_SENSE = "ready-human-only-no-sense"
READY_HUMAN_ONLY_UNAPPROVED = "ready-human-only-unapproved"
READY_HUMAN_ONLY_STALE = "ready-human-only-stale-approval"
READY_APPROVAL_UNDECLARED = "ready-approval-for-undeclared-criterion"
READY_APPROVAL_MALFORMED = "ready-approvals-unreadable"
READY_GAP_TASK_MISSING = "ready-gap-task-missing"
READY_GAP_TASK_DROPPED = "ready-gap-task-dropped"
READY_GAP_TASK_DONE = "ready-gap-task-done"
READY_GAP_TASK_NOT_A_GAP_TASK = "ready-gap-task-not-a-gap-task"
READY_GAP_TASK_UNREADABLE = "ready-gap-task-unreadable"
READY_REASON_CODES = frozenset(
    {
        READY_NO_CLASS,
        READY_STOPGAP_NO_LINK,
        READY_STOPGAP_BAD_LINK,
        READY_TWO_CLASSES,
        READY_HUMAN_ONLY_NO_SENSE,
        READY_HUMAN_ONLY_UNAPPROVED,
        READY_HUMAN_ONLY_STALE,
        READY_APPROVAL_UNDECLARED,
        READY_APPROVAL_MALFORMED,
        READY_GAP_TASK_MISSING,
        READY_GAP_TASK_DROPPED,
        READY_GAP_TASK_DONE,
        READY_GAP_TASK_NOT_A_GAP_TASK,
        READY_GAP_TASK_UNREADABLE,
    }
)
READY_WAITING_UNREADABLE = "waiting-unreadable"
READY_DUPLICATE_APPROVALS_HEADING = "duplicate-human-only-approvals-heading"

# Fail-closed backstop against a pathologically large vault record, ahead of
# an eight-agent dispatch that runs this gate first. A real spec body is
# kilobytes; 256 KiB is generous headroom over that while still bounding the
# work this gate (and the regex walk over it) will do on a single stdin read.
_MAX_STDIN_BYTES = 256 * 1024

# ---------------------------------------------------------------------------
# AC3 — inline code span classification
# ---------------------------------------------------------------------------

_CODE_SPAN_RE = re.compile(r"`([^`\n]+)`")

_ALLOW_SPAN_PATTERNS = [
    re.compile(r"^/[A-Za-z][\w:-]*$"),  # slash-command, e.g. /craft:slice
    re.compile(r"^--?[A-Za-z][\w-]*$"),  # CLI flag, e.g. --related, -v
    re.compile(r"^[a-z][a-z0-9]*(?:\s+[a-z][a-z0-9]*)+$"),  # CLI subcommand, e.g. lore areas
    re.compile(r"^\*\*[^*]+:\*\*$"),  # record field label, e.g. **Covers:**
    re.compile(r"^#{1,6}\s+\S.*$"),  # section heading, e.g. ## Slices
]

_REFUSE_SPAN_PATTERNS = [
    # path with extension — the 1-5-character extension must contain a
    # letter, so a purely numeric dotted literal (`2.0`, `v2.1`, `1.2.3`) is
    # not classified as a file path; a real extension (`.py`, `.md`, `.sql`,
    # `.ts`) always carries one.
    re.compile(r"^[\w./-]*[\w-]\.(?=[A-Za-z0-9]{1,5}$)[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*$"),
    re.compile(r"^[\w./-]+:\d+(?:-\d+)?$"),  # path:line or path:line-line
    re.compile(r"^[A-Za-z_][\w.]*\([^)]*\)$"),  # call syntax
    re.compile(r"^(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+/\S*$"),  # HTTP verb + path
    re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$"),  # snake_case
    # CamelCase — genuine case alternation required (at least one
    # upper-to-lower AND one lower-to-upper transition), per U1's binding
    # correction: an all-caps closed-vocabulary token (WHERE, KEEP, DELETE)
    # must certify, not refuse.
    re.compile(r"^[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+$"),
    re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$"),  # dotted
    re.compile(r"^[A-Za-z_]\w*(?:::[A-Za-z_]\w*)+$"),  # ::-joined
    re.compile(r"^[A-Za-z_]\w*\[[^\]]*\]$"),  # subscripted
]


def _classify_span(span: str) -> str | None:
    """Return "allow", "refuse", or None (matches neither — allowed by the
    precision-first default). Allow-list is checked first."""
    for pattern in _ALLOW_SPAN_PATTERNS:
        if pattern.match(span):
            return "allow"
    for pattern in _REFUSE_SPAN_PATTERNS:
        if pattern.match(span):
            return "refuse"
    return None


def _offending_spans(text: str) -> list[str]:
    return [s for s in _CODE_SPAN_RE.findall(text) if _classify_span(s) == "refuse"]


# ---------------------------------------------------------------------------
# Credential scrub — the same pattern family `_shared/security.md`'s
# credential-pattern scrub guards, applied here to any span text this gate
# is about to echo into a refusal. Reimplemented rather than imported: no
# importable Python module carries that prose regex list, and this gate is
# code, not the skill prose the scrub's "run it by reference" rule targets.
# ---------------------------------------------------------------------------

# The qualifier stretch between a keyword and its separator is bounded at 64
# characters (the arrow pattern's bound too): an unbounded stretch ran
# quadratic on repeated keywords ("token" x 10,000 took about 19 s). A
# compound key name carrying more than 64 characters after the keyword is the
# documented edge this pattern no longer matches; every realistic name
# (AWS_SECRET_ACCESS_KEY, API_KEY_ID, SECRET_KEY) is far inside it.
# `/` is in the base64 alphabet, so the high-entropy pattern also matches a long
# file path such as tools/craft/plugins/craft/scripts/ (the match stops at the
# first `.`, `-` or `_`). A match with at least two `/` whose parts are each
# lowercase letters alone, except that the last part may be letters of either
# case (a file name such as SKILL.md or DashboardViewer.tsx), is a path and is
# left as it is. Every secret format this list covers has digits, or capitals
# spread through it; a random 32-byte base64 token puts its first two slashes
# after runs of lowercase letters alone, and has no digit, `+` or `/` after
# them, far too rarely to matter.
_HIGH_ENTROPY_BASE64 = re.compile(r"\b[A-Za-z0-9+/]{32,}={0,2}\b")
_LOWERCASE_PATH_RE = re.compile(r"/?[a-z]+(?:/[a-z]+)+/[A-Za-z]+/?")

_CREDENTIAL_PATTERNS = [
    re.compile(
        r"(?i)(secret|token|passwd|password|api[_-]?key)[A-Za-z0-9_-]{0,64}['\"]?"
        r"(?:\s*=>\s*(?:\"[^\"]*\"|'[^']*'|\S+)"
        r"|\s{0,8}->\s{0,8}(?:\"[^\"]*\"|'[^']*'|(?=\S{6})(?=[^\s\d]{0,63}\d)\S+))"
    ),
    re.compile(
        r"(?i)(secret|token|passwd|password|api[_-]?key)[A-Za-z0-9_-]{0,64}['\"]?\s*[=:]\s*"
        r"(?:\"[^\"]*\"|'[^']*'|\S+)"
    ),
    re.compile(
        r"(?i)\b(xoxe(?:\.xox[a-z])?-[A-Za-z0-9-]{20,}|(?:sk|rk)_test_[A-Za-z0-9]{16,}|"
        r"whsec_[A-Za-z0-9]{24,}|(?-i:ASIA[0-9A-Z]{16}))(?:\b|(?<=\.))"
    ),
    re.compile(
        r"(?i)\b(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|gho_[A-Za-z0-9]{36}|"
        r"glpat-[A-Za-z0-9_-]{20}|xox[baprs]-[A-Za-z0-9-]+|(?:sk|rk)_live_[A-Za-z0-9]+|"
        r"AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9_-]{32,}|github_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}|gh[sur]_[A-Za-z0-9]{36}|np[m]_[A-Za-z0-9]{36}|xapp-[0-9]-[A-Za-z0-9-]+|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*)(?:\b|(?<=\.))"
    ),
    re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-+/=~]+"),
    re.compile(r"(?i)api[_-]?key['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)authorization['\"]?\s*[:=]\s*basic\s+\S+"),
    re.compile(
        r"(?i)(?<!-)--(?=[A-Za-z0-9_-]{0,255}?(?:secret|token|passwd|password|api[_-]?key))[A-Za-z0-9_-]{0,1024}+\s+\S+"
    ),
    re.compile(r"(?i)\b(password|passwd|passphrase)\s+(is|was)\s+\S+"),
    _HIGH_ENTROPY_BASE64,
    re.compile(r"\b[A-Fa-f0-9]{40,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

# A raw control byte this gate might scrub before neutralization runs (there
# is no such call site today, but nothing prevents one), or — the actual
# vulnerable case — the visible escaped form `_neutralize_control_chars` below
# produces when it runs first, as every current call site does. Both forms
# split a fixed-format pattern's match exactly as the raw byte would, for a
# pattern family whose character classes exclude `\`, `x`/`u`/`U`, and hex
# digits (AKIA, base64-shaped, hex-shaped, PEM headers). Collapsing both forms
# away before deciding whether a credential-shaped match exists closes that
# gap without changing the character range this module neutralizes. Each
# alternative is a fixed-width match (`\xHH`, `\uHHHH`, `\UHHHHHHHH` — the
# same three escape widths Python's own string literals use, keyed off the
# codepoint's own magnitude in `_neutralize_control_chars` below) so a literal
# hex digit immediately following a genuine escape is never swallowed into it.
_ESCAPED_CONTROL_CHAR_RE = re.compile(
    r"\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}"
)


def _apply_credential_patterns(text: str) -> str:
    for pattern in _CREDENTIAL_PATTERNS:
        text = pattern.sub(_redacted_unless_a_path if pattern is _HIGH_ENTROPY_BASE64 else "[redacted]", text)
    return text


def _redacted_unless_a_path(match: re.Match) -> str:
    return match.group(0) if _LOWERCASE_PATH_RE.fullmatch(match.group(0)) else "[redacted]"


def _scrub_credential_shaped(text: str) -> str:
    """Redact every credential-shaped span in `text`. The match *decision* is
    made against a collapsed view with every raw control byte and every
    already-escaped `\\xNN` sequence removed — never against `text` itself —
    so a control byte (raw or pre-neutralized) cannot split a fixed-format
    secret's match and dodge the scrub by hiding the split from it. Only when
    that collapsed view actually contains a credential-shaped match does this
    return the collapsed, scrubbed result in place of `text`; otherwise `text`
    is scrubbed and returned unchanged in shape, exactly as before."""
    collapsed = _ESCAPED_CONTROL_CHAR_RE.sub("", _CONTROL_CHAR_RE.sub("", text))
    if collapsed != text:
        scrubbed_collapsed = _apply_credential_patterns(collapsed)
        if scrubbed_collapsed != collapsed:
            return scrubbed_collapsed
    return _apply_credential_patterns(text)


scrub_credential_shaped = _scrub_credential_shaped
"""Public name for `_scrub_credential_shaped`, for callers outside this module."""


# ---------------------------------------------------------------------------
# Control-character neutralization — a separate concern from the credential
# scrub above, applied at the same single output-join site. Several refuse
# patterns (call syntax, HTTP verb + path, subscript) place no character
# restriction on part of their match, so a vault-sourced span carrying a raw
# ESC byte (or any other non-printable code point) is legal input. Echoing it
# unneutralized is terminal-escape injection into a human's terminal and, per
# the gauntlet skill's contract to re-quote a refused span verbatim,
# prompt injection into the operator agent reading this gate's own output.
# Every non-printable code point (C0 controls except tab/newline/CR, and the
# C1 range) is escaped to a visible `\xNN` form — legible as evidence, inert
# as a terminal control sequence. Unicode category Zl/Zp (U+2028 LINE
# SEPARATOR, U+2029 PARAGRAPH SEPARATOR — invisible to the CommonMark line
# grammar this gate parses with, but treated as line breaks by a caller's
# `str.splitlines()`, which is how a hostile span forges extra lines into
# this gate's own output) and category Cf (bidi/format controls — U+202E
# RIGHT-TO-LEFT OVERRIDE and U+202C POP DIRECTIONAL FORMATTING chief among
# them, the Trojan-Source visual-spoofing pair) are neutralized the same way.
# The escape width is keyed off the codepoint's own magnitude — `\xHH` (C0/C1,
# unchanged from before), `\uHHHH` (the rest of the Basic Multilingual Plane,
# where every Zl/Zp/Cf codepoint below U+10000 lives), `\UHHHHHHHH` (beyond
# it) — the same three widths Python's own string literals use, so a literal
# hex digit immediately following a genuine escape is never ambiguous with
# one more digit of it.
# ---------------------------------------------------------------------------

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_NEUTRALIZE_UNICODE_CATEGORIES = frozenset({"Cf", "Zl", "Zp"})


def _escape_one(ch: str) -> str:
    codepoint = ord(ch)
    if codepoint <= 0xFF:
        return f"\\x{codepoint:02x}"
    if codepoint <= 0xFFFF:
        return f"\\u{codepoint:04x}"
    return f"\\U{codepoint:08x}"


def _neutralize_control_chars(text: str) -> str:
    return "".join(
        _escape_one(ch)
        if _CONTROL_CHAR_RE.match(ch) or unicodedata.category(ch) in _NEUTRALIZE_UNICODE_CATEGORIES
        else ch
        for ch in text
    )


# ---------------------------------------------------------------------------
# AC4 — verification trailer
# ---------------------------------------------------------------------------

_TRAILER_RE = re.compile(r"\*\s*Verified\s+by:\s*([^*]+?)\.?\s*\*", re.IGNORECASE)
_METHOD_SPLIT_RE = re.compile(r"\s*,\s*|\s+and\s+", re.IGNORECASE)


def _normalize_method(token: str) -> str:
    return re.sub(r"\s+", "-", token.strip().lower())


def _check_trailer(text: str) -> tuple[str | None, str | None]:
    """Return (problem_message_or_None, normalized_method_or_None)."""
    matches = list(_TRAILER_RE.finditer(text))
    # A second unmasked trailer anywhere in the bullet is refused before a
    # single trailer's own token count is even considered — the same
    # find-every-occurrence discipline `observation_gate.find_covers_field`
    # applies to a duplicate `**Covers:**` line, so "exactly one" holds
    # across trailers, not just within the first one found.
    if len(matches) > 1:
        return (
            f"criterion carries {len(matches)} verification trailers; "
            "exactly one is required"
        ), None
    m = matches[0] if matches else None
    if not m or not _is_meaningfully_nonempty(m.group(1)):
        return "carries no verification trailer naming a sanctioned method", None

    # A wrapped trailer (`*Verified by: automated\n  assertion.*`) captures
    # its embedded newline and indentation raw — flatten internal
    # whitespace runs (including the newline) to a single space before
    # tokenizing, so a trailer split across a line wrap is not misread as
    # naming two methods.
    raw = " ".join(m.group(1).split())
    tokens = [t for t in _METHOD_SPLIT_RE.split(raw) if t.strip()]
    if len(tokens) != 1:
        return (
            "verification trailer must name exactly one sanctioned method, "
            f"found {len(tokens)}: {raw.strip()!r}"
        ), None

    normalized = _normalize_method(tokens[0])
    if normalized not in _SANCTIONED_METHODS:
        return (
            f"verification trailer names unsanctioned method {normalized!r} — "
            f"sanctioned methods are: {', '.join(sorted(_SANCTIONED_METHODS))}"
        ), None

    return None, normalized


# ---------------------------------------------------------------------------


def _snippet(text: str, limit: int = 48) -> str:
    # Scrub before truncating: a length-anchored credential pattern
    # (`ghp_[A-Za-z0-9]{36}`, `{32,}`, `{40,}`, …) can straddle the
    # truncation boundary, leaving only a short non-matching prefix inside
    # the cut — a scrub that runs afterward, on the already-truncated text,
    # never sees the whole token and cannot redact it.
    flat = _scrub_credential_shaped(" ".join(text.split()))
    return flat if len(flat) <= limit else flat[:limit] + "…"


# ---------------------------------------------------------------------------
# Ready mode — class grammar, approvals and set-aside exemption
# ---------------------------------------------------------------------------

APPROVALS_HEADING = "## Human-only approvals"
_APPROVAL_RE = re.compile(r"^- \*\*(AC[1-9][0-9]{0,8})\*\* — approved — ([0-9a-f]{64})$")
_STOPGAP_RE = re.compile(r"\*\s*Stopgap:([^*]*)\*", re.IGNORECASE)
_HUMAN_ONLY_RE = re.compile(r"\*\s*Human-only:([^*]*)\*", re.IGNORECASE)
_LINK_RE = re.compile(r"([a-z0-9][a-z0-9._-]*)/task/([a-z0-9][a-z0-9._-]*)")
_SENSE_SEPARATOR = "—"


def fingerprint(criterion_text: str) -> str:
    """SHA-256 hex of a criterion's bullet text after NFKC normalization and
    whitespace collapse, so a reflow or a non-breaking space leaves it
    unchanged and any changed word (the sense and the why-clause included)
    changes it."""
    normalized = " ".join(unicodedata.normalize("NFKC", criterion_text).split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Refusal:
    identifier: str
    code: str
    message: str


@dataclass(frozen=True)
class ReadyResult:
    refusals: tuple[Refusal, ...]
    classes: tuple[tuple[str, str], ...]
    stopgaps: tuple[tuple[str, str, str], ...]  # (criterion id, vault, task name)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _clean(text: str, limit: int = 120) -> str:
    cleaned = _scrub_credential_shaped(_neutralize_control_chars(_flat(text)))
    return cleaned if len(cleaned) <= limit else cleaned[:limit] + "…"


clean_text = _clean
"""Public name for `_clean`, for callers outside this module."""


def _parse_approvals(spec_body: str) -> tuple[dict[str, str], list[Refusal]]:
    lines, masked = markdown_section.split_body(spec_body)
    located = markdown_section.section_range(
        lines, masked, APPROVALS_HEADING, READY_DUPLICATE_APPROVALS_HEADING
    )
    approvals: dict[str, str] = {}
    problems: list[Refusal] = []
    if located is None:
        return approvals, problems
    start, end = located
    for line, is_masked in zip(lines[start + 1 : end], masked[start + 1 : end]):
        if is_masked or not line.strip():
            continue
        m = _APPROVAL_RE.match(line.rstrip())
        if m is None:
            problems.append(
                Refusal(
                    "approvals",
                    READY_APPROVAL_MALFORMED,
                    f"unreadable line {_clean(line, 60)!r} — write it as "
                    "'- **ACn** — approved — <fingerprint>' or remove it",
                )
            )
        elif m.group(1) in approvals:
            problems.append(
                Refusal(
                    m.group(1),
                    READY_APPROVAL_MALFORMED,
                    "approved twice — keep one approval line",
                )
            )
        else:
            approvals[m.group(1)] = m.group(2)
    return approvals, problems


def certify_ready(spec_body: str) -> ReadyResult:
    """Certify the class of every criterion from the document alone. Raises
    `waiting.WaitingParseError` or `covers_gate.DuplicateHeadingError` when a
    section it must read cannot be read."""
    entries = covers_gate.parse_criteria_with_text(spec_body)
    set_aside = {
        e.criterion_id
        for e in waiting.parse_waiting(spec_body)
        if e.kind == "set aside" and e.status == "waiting"
    }
    approvals, malformed = _parse_approvals(spec_body)
    refusals: list[Refusal] = list(malformed)
    classes: list[tuple[str, str]] = []
    stopgaps: list[tuple[str, str, str]] = []
    declared = {identifier for identifier, _ in entries if identifier is not None}

    for identifier, text in entries:
        if identifier is None:
            continue
        _problem, method = _check_trailer(text)
        if method is None:
            continue  # the default checks already report the trailer
        if method != "manual-check":
            classes.append((identifier, "machine-verified"))
            continue
        if identifier in set_aside:
            classes.append((identifier, "set-aside"))
            continue
        flat = _flat(text)
        stopgap_found = _STOPGAP_RE.findall(flat)
        human_found = _HUMAN_ONLY_RE.findall(flat)

        def refuse(code: str, message: str, identifier: str = identifier) -> None:
            refusals.append(Refusal(identifier, code, message))

        if len(stopgap_found) + len(human_found) > 1:
            refuse(
                READY_TWO_CLASSES,
                "states more than one class — keep exactly one of Stopgap or Human-only",
            )
        elif stopgap_found:
            link = stopgap_found[0].strip()
            if link.endswith("."):
                link = link[:-1].strip()
            m = _LINK_RE.fullmatch(link)
            if not link:
                refuse(
                    READY_STOPGAP_NO_LINK,
                    "Stopgap names no gap task — write *Stopgap: <vault>/task/<name>.*",
                )
            elif m is None:
                refuse(
                    READY_STOPGAP_BAD_LINK,
                    f"Stopgap link {_clean(link, 80)!r} is not <vault>/task/<name> — "
                    "name the gap task as <vault>/task/<name>",
                )
            else:
                classes.append((identifier, "stopgap"))
                stopgaps.append((identifier, m.group(1), m.group(2)))
        elif human_found:
            body = human_found[0].strip()
            sense = body.partition(_SENSE_SEPARATOR)[0].strip().rstrip(".").strip()
            if not _is_meaningfully_nonempty(sense):
                refuse(
                    READY_HUMAN_ONLY_NO_SENSE,
                    "Human-only names no sense or act — write "
                    "*Human-only: <sense or act> — <why no instrument can stand in>.*",
                )
            elif identifier not in approvals:
                refuse(
                    READY_HUMAN_ONLY_UNAPPROVED,
                    f"Human-only ({_clean(sense, 80)}) has no line in {APPROVALS_HEADING} — "
                    "put it to the operator for approval",
                )
            elif approvals[identifier] != fingerprint(text):
                refuse(
                    READY_HUMAN_ONLY_STALE,
                    f"Human-only ({_clean(sense, 80)}) was reworded since it was approved — "
                    "put it to the operator for approval again",
                )
            else:
                classes.append((identifier, "human-only"))
        else:
            refuse(
                READY_NO_CLASS,
                "manual check states no class — add *Stopgap: <vault>/task/<name>.* linking "
                "the gap task for the missing means, or *Human-only: <sense or act> — <why no "
                "instrument can stand in>.* for the operator to approve, or set it aside in ## Waiting",
            )

    for identifier in approvals:
        if identifier not in declared:
            refusals.append(
                Refusal(
                    identifier,
                    READY_APPROVAL_UNDECLARED,
                    "has an approval line but the spec declares no such criterion — "
                    f"remove the line from {APPROVALS_HEADING}",
                )
            )
    return ReadyResult(tuple(refusals), tuple(classes), tuple(stopgaps))


_GAP_TASK_REFUSALS = {
    gap_task.MISSING: (READY_GAP_TASK_MISSING, "gap task {link} does not exist — create it or fix the link"),
    gap_task.DROPPED: (
        READY_GAP_TASK_DROPPED,
        "gap task {link} is dropped, so the means will not come — link a live gap task or "
        "set the criterion aside in ## Waiting",
    ),
    gap_task.DONE: (
        READY_GAP_TASK_DONE,
        "gap task {link} is done, so the means now exists — reword the criterion to an "
        "automated assertion (*Verified by: automated assertion.*) and drop the Stopgap",
    ),
    gap_task.NOT_A_GAP_TASK: (
        READY_GAP_TASK_NOT_A_GAP_TASK,
        "{link} is not a gap task ({detail}) — fix the task record",
    ),
    gap_task.COULD_NOT_CHECK: (
        READY_GAP_TASK_UNREADABLE,
        "could not check gap task {link} ({detail}) — retry once the vault is readable",
    ),
}


def check_gap_tasks(
    stopgaps: tuple[tuple[str, str, str], ...], runner=None
) -> tuple[list[Refusal], bool]:
    """One refusal per stopgap whose gap task is not live, and whether any could not
    be checked."""
    refusals: list[Refusal] = []
    unreadable = False
    for identifier, vault, name in stopgaps:
        result = gap_task.status(vault, name, runner)
        if result.state == gap_task.LIVE:
            continue
        code, template = _GAP_TASK_REFUSALS[result.state]
        link = f"{vault}/task/{name}"
        refusals.append(
            Refusal(identifier, code, template.format(link=link, detail=_clean(result.detail, 160)))
        )
        unreadable = unreadable or result.state == gap_task.COULD_NOT_CHECK
    return refusals, unreadable


def _err(msg: str) -> None:
    print(f"criterion-gate: {msg}", file=sys.stderr)


def main(argv: list[str], runner=None) -> int:
    if "--help" in argv or "-h" in argv:
        print(f"usage: criterion_gate.py [{READY_FLAG}]  (spec body on stdin)")
        return 0
    return certify(READY_FLAG in argv, sys.stdin.buffer.read(_MAX_STDIN_BYTES + 1), runner)


def certify_outcome(ready: bool, raw: bytes, runner=None) -> tuple[int, str | None]:
    """The gate's whole run over `raw`, the spec body as read from stdin (at most one byte
    over the cap, so an oversized body is still refused): prints to stdout and stderr and
    returns the exit code and, for the one refusal a caller may decide on, its reason code: only a spec
    with no `**ACn.**` identifiers returns `_ZERO_CRITERIA_REASON_CODE`, every other outcome None.
    `ready_flip.py` calls it in-process with its own lore runner and never reads the printed text."""
    if len(raw) > _MAX_STDIN_BYTES:
        _err(
            f"reason: spec body on stdin exceeds the {_MAX_STDIN_BYTES}-byte "
            "cap — refusing rather than certifying a truncated document"
        )
        _err(f"reason-code: {_STDIN_TOO_LARGE_REASON_CODE}")
        return 2, None

    try:
        spec_body = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        _err(f"reason: spec body on stdin is not valid UTF-8: {e}")
        _err(f"reason-code: {_NON_UTF8_STDIN_REASON_CODE}")
        return 2, None
    if not spec_body.strip():
        _err("reason: spec body on stdin is empty")
        _err(f"reason-code: {_EMPTY_STDIN_REASON_CODE}")
        return 2, None

    lines = covers_gate._COMMONMARK_LINE_RE.split(spec_body)
    if _ends_inside_masked_region(lines):
        _err(
            "reason: the document ends while still inside an open fenced code "
            "block or an open HTML comment — cannot certify what a masked "
            "criterion might carry"
        )
        _err(f"reason-code: {_UNTERMINATED_MASKED_REGION_REASON_CODE}")
        return 2, None

    try:
        entries = covers_gate.parse_criteria_with_text(spec_body)
    except covers_gate.DuplicateHeadingError as e:
        _err(f"reason: {e}")
        _err(f"reason-code: {e.reason_code}")
        return 2, None
    except ValueError as e:
        _err(f"reason: {e}")
        return 2, None

    identified = [identifier for identifier, _text in entries if identifier is not None]
    if not identified:
        _err(
            f"reason: spec declares no criterion identifiers under {_AC_HEADING!r} "
            "— this is the legacy shape a spec predating the **ACn.** convention "
            "carries"
        )
        _err(f"reason-code: {_ZERO_CRITERIA_REASON_CODE}")
        return 2, _ZERO_CRITERIA_REASON_CODE

    ready_result: ReadyResult | None = None
    if ready:
        try:
            ready_result = certify_ready(spec_body)
        except waiting.WaitingParseError as e:
            _err(f"reason: {_clean(str(e), 200)}")
            _err(f"reason-code: {READY_WAITING_UNREADABLE}")
            return 2, None
        except covers_gate.DuplicateHeadingError as e:
            _err(f"reason: {e}")
            _err(f"reason-code: {READY_DUPLICATE_APPROVALS_HEADING}")
            return 2, None

    gap_unreadable = False
    if ready_result is not None and ready_result.stopgaps:
        gap_refusals, gap_unreadable = check_gap_tasks(ready_result.stopgaps, runner)
        ready_result = ReadyResult(
            ready_result.refusals + tuple(gap_refusals), ready_result.classes, ready_result.stopgaps
        )

    violations: list[str] = []
    certified: list[tuple[str, str]] = []
    for identifier, text in entries:
        if identifier is None:
            violations.append(
                f"bullet with no **ACn.** identifier in a section that declares "
                f"identifiers: {_snippet(text)!r}"
            )
            continue

        offending = _offending_spans(text)
        if offending:
            violations.append(
                f"{identifier} carries implementation-identifier span(s): "
                f"{', '.join(offending)}"
            )

        trailer_problem, method = _check_trailer(text)
        if trailer_problem:
            violations.append(f"{identifier} {trailer_problem}")
        elif not offending:
            certified.append((identifier, method))  # type: ignore[arg-type]

    if violations:
        # Every violation message is built from vault-sourced spec text —
        # an offending span, a raw trailer, a normalized method token, or an
        # unidentified bullet's snippet — so the scrub is applied once, here,
        # at the single point refusal text reaches output. Three separate
        # sites each scrubbing their own fragment is how a fourth message
        # reintroduces the leak; one scrub at the output boundary cannot be
        # bypassed by adding a message. Control-character neutralization
        # runs first, over the raw text, so a vault author cannot use a
        # control byte to split a credential pattern's match and dodge the
        # scrub that follows.
        joined = _neutralize_control_chars("; ".join(violations))
        _err(f"reason: {_scrub_credential_shaped(joined)}")

    if ready_result is not None:
        for refusal in ready_result.refusals:
            line = f"{refusal.identifier}: [{refusal.code}] {refusal.message}"
            _err(f"ready-refusal: {_scrub_credential_shaped(_neutralize_control_chars(line))}")

    if gap_unreadable:
        return 2, None
    if violations or (ready_result is not None and ready_result.refusals):
        return 1, None

    if ready_result is None:
        for identifier, method in certified:
            print(f"{identifier}: {method}")
        return 0, None

    classes = dict(ready_result.classes)
    links = {i: f"{v}/task/{n}" for i, v, n in ready_result.stopgaps}
    for identifier, method in certified:
        klass = classes[identifier]
        if klass == "stopgap":
            klass = f"stopgap {links[identifier]}"
        print(f"{identifier}: {method} [{klass}]")
    return 0, None


def certify(ready: bool, raw: bytes, runner=None) -> int:
    """`certify_outcome`'s exit code alone."""
    return certify_outcome(ready, raw, runner)[0]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
