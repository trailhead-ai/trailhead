#!/usr/bin/env python3
"""Candidate-set gate — derives the slice loop's candidate set and its
termination eligibility from a spec's declared criteria and its `## Slices`
ledger, BEFORE a caller decides whether to select another slice or stop.

Usage:
    lore record show spec/<name> | candidate_set.py
    lore record show spec/<name> | candidate_set.py --criteria-state state.json

The spec body arrives on stdin. The one optional flag, `--criteria-state`,
names a file holding the JSON that `lore record criteria spec/<name>` prints;
it supplies the one fact the body cannot — which criteria an amend removed
(see "Removed criteria" below). `--help` answers before stdin is read. This
is the opposite CLI convention from `covers_gate.py`, whose flags carry a
caller-drafted value to certify: this gate still derives its answer from the
document, and the flag only adds context to read it by.

Criterion identifiers, the CommonMark line splitter, the fenced-block-and
-HTML-comment masker, and the heading-uniqueness check are all imported from
the sibling `covers_gate.py` — never re-derived here, so the two gates cannot
disagree about what a criterion is or about what counts as document
structure. The ledger scan below is this gate's only new parsing, and it
reads through those same primitives: lines are split on the CommonMark line
grammar only (`\\r\\n`, `\\r`, `\\n` — never Python's broader
`str.splitlines()`); fenced code blocks (``` or ~~~, any info string) and
CommonMark HTML comments (`<!-- ... -->`, to end of document if never
closed) are invisible to both the heading search and the ledger scan; the
`## Slices` heading is anchored at line start, case-insensitively, so an
inline mid-sentence mention does not satisfy it; and a second unmasked
`## Slices` heading is a fail-closed integrity error rather than a silent
substitution of one ledger for another.

A `## Slices` ledger entry's coverage tokens are the trailing fields of its
parenthetical, after `task/<id>` and `closed <date>`: an optional `covers`
field, an optional `partially covers` field, or both:

    - **<title>** — <value claim>. (`task/<id>`, closed <date>, covers AC2, AC5)
    - **<title>** — <value claim>. (`task/<id>`, closed <date>, partially covers AC7)
    - **<title>** — <value claim>. (`task/<id>`, closed <date>, covers AC5, partially covers AC2)

The `partially covers` field is split off the parenthetical text BEFORE the
`covers` field's regex is applied to what remains — appending an optional
group to the existing `covers` pattern would let its greedy match swallow
the trailing `partially covers` field instead of stopping before it. Both
fields go through the same `parse_covers` used for the drafted
`--covers`/`--partial-covers` flags in `covers_gate.py`, so a malformed or
undeclared identifier in either field is rejected identically.

An entry is scored as a whole — a `- ` bullet plus every continuation line up
to the next entry or the end of the section — never one physical line at a
time. The stored ledger shape wraps a long value claim across several
physical lines, with the trailing parenthetical landing on a continuation
line of its own; scoring physical lines instead of logical entries would read
every wrapped entry's continuation lines, including its coverage token, as
unrelated content and lose its coverage outright. The same mechanism that
makes a wrapped value claim's coverage findable also means unmarked prose
between two entries (an operator note, a stray sub-heading) is read as a
continuation line of the entry above it: it pushes that entry's trailing
parenthetical off the end of the joined text, so the whole entry fails to
parse and that entry's own coverage is dropped. The same merge can also
re-attribute a coverage token rather than merely drop it: because
`_LEDGER_TRAILING_PAREN_RE` reads only the last parenthetical in the merged
text, two ledger entries torn and interleaved by concurrent appends — not
just unmarked prose — can leave a token one entry actually wrote read as
belonging to a different entry the merge left in front of it. Either way
this stays fail-closed, not unsafe — the union is reported ineligible
rather than fabricated complete — but "fail-closed" means no coverage is
invented out of nothing, not that a surviving token is always attributed to
the entry that wrote it.

An entry with neither coverage token (predates both fields) contributes no
identifier to either set and makes the coverage union unverifiable as
complete — it is a legacy entry, never a fabricated full-coverage claim. An
entry carrying either field, or both, is a modern entry for eligibility
purposes: only an entry carrying neither keeps `complete-eligible: no` —
unless the spec's `## Follow-ups` section has an entry whose status is
`done by task/<that entry's own task id>`, which credits that entry as
carrying a token (a `folded into` or `dropped` entry credits nothing, and an
unparseable section credits nothing). Full
coverage wins over partial for the same identifier regardless of which
ledger line carries which field — the union across lines is order-free, so a
later full-coverage entry resolves an earlier partial claim on the same
identifier the same way an earlier full-coverage entry does. So
does a line inside `## Slices` that reads as an attempted ledger entry but
does not match the canonical top-level `- ` bullet — indented, marked with
`* ` instead of `- `, or using a numbered-list marker (`1.`, `2)`) — since the
bullet regex misses it entirely: this makes the union unverifiable too, the
same as a legacy entry, rather than leaving it invisible to the eligibility
rule, and it does so regardless of whether that line sits before or after
the canonical entries in the section. A spec with no `## Slices` section, or
one with no ledger entries yet, is an empty ledger: no coverage, and
eligible, since there is nothing left unaccounted for.

Stdout on success (exit 0), one token per line, in this order:

    criteria: AC1, AC2, ..., AC9
    covered: AC1, AC2
    candidates: AC3, ..., AC9
    partial: AC7
    waiting: AC2
    entries-open: F1
    entries-awaiting-operator: F4
    entries-folded: F2, F3
    complete-eligible: yes

`covered:`, `candidates:`, `partial:`, `waiting:`, `entries-open:`,
`entries-awaiting-operator:` and `entries-folded:` print `none` when empty.
`candidates:` is computed against the fully covered set and the waiting set —
a criterion covered only partially remains a candidate on every subsequent
pass, and it is never listed on `partial:` once a later entry fully covers it.
A criterion leaves `candidates:` while any of its `## Waiting` entries has the
status `waiting` as its latest history line, and `waiting:` lists those
declared identifiers in declared order; entries whose latest status is
`passed`, `closed`, `failed` or `released` exclude nothing. The `## Waiting` section is
read only through `waiting.parse_waiting`. Any waiting entry, including one
naming an identifier the spec does not declare, makes `complete-eligible:`
`no` whatever the ledger says. `entries-open:`, `entries-awaiting-operator:` and
`entries-folded:` list, in section order, the ids of the spec's `## Follow-ups` entries whose status is
`open` with no checker drop or merge as its governing verdict, `open` with one
(an entry awaiting the operator's answer), and `folded into task/<id>`;
`done by` and `dropped` entries appear in none, and a spec with no such section
prints `none` for all three. Any entry in any of the lists makes
`complete-eligible:` `no`, and none of them changes `candidates:`.
`complete-eligible:` is `yes` only when every
ledger entry carries at least one coverage token
(`covers`, `partially covers`, or both) and every non-blank line in the
section either belongs to a canonical entry (its bullet or one of its
continuation lines) or is blank; a single legacy entry (neither field), or a
single non-canonical marker line — wherever in the section it sits — makes it
`no`, because the union is then known to be incomplete or unverifiable and no
caller may report the spec complete on it.

A within-entry duplicate identifier (`covers AC1, AC1`) is rejected the same
way `covers_gate.py` rejects a duplicate in a drafted `--covers` value,
because both go through the shared `parse_covers`: fail-closed as a
malformed coverage token, not silently deduplicated. This applies to the
`partially covers` field identically.

Removed criteria (`--criteria-state <path>`): an amend can remove a criterion
from a spec whose `## Slices` ledger already records coverage of it, and the
ledger is append-only. The state file is a JSON object with the keys
`record` (a string), `declared` (a list of `^AC[0-9]+$` strings exactly as the
body declares them, so repeats and non-canonical forms such as `AC007` are
allowed) and `removed` (a list of unique canonical `^AC[1-9][0-9]{0,8}$`
identifiers); either list may be empty. It may also carry `reopened` (a
non-empty object from canonical identifier to a list, possibly empty, of unique
task ids matching `^[a-z0-9][a-z0-9._-]*$`) and `closed` (a non-empty list of
unique canonical identifiers), each present only when non-empty; an identifier
in `removed`, or in both `reopened` and `closed`, is malformed, and one the
body does not declare contradicts it. A `covers` or
`partially covers` token naming an identifier in `removed` is void: it is not
counted as covered or partial, is not an undeclared identifier, and does not
change `complete-eligible` (the entry still carries a coverage token). With the
flag, three more lines follow `complete-eligible:`, in this order: `void:`,
`closed:` and `closed-uncounted:`. Without the flag the six lines above are
the whole output.

`reopened` maps an identifier to the snapshot of ledger task ids that covered
it when an amend reopened it. A `covers` or `partially covers` token naming a
reopened identifier is void when its ledger entry's task id is in that
identifier's snapshot: it is neither covered nor partial, and it does not
change `complete-eligible` (the entry still carries a coverage token). An
entry outside the snapshot — one appended after the reopen — counts normally,
a reopened identifier with an empty snapshot is unaffected, and a snapshot id
no longer in the ledger changes nothing. `void:` lists every void identifier
the ledger named, deduplicated and in numeric order, merging the two causes as
`<id> (removed by amend)` and `<id> (reopened by amend)`, or `none`.

`closed` names identifiers an amend closed. A closed identifier counts as
covered — for `covered:`, `candidates:` and therefore termination — when any
ledger entry names it in either field, and it then leaves `partial:`.
`closed:` lists the closed identifiers so counted, in numeric order, and
`closed-uncounted:` those no ledger entry names, which stay candidates; each
prints `none` when empty. The state's producer folds history so an identifier
is never both reopened and closed: a close after a reopen leaves only the
close, which counts the identifier covered again, tokens the reopen voided
included. An identifier that is neither declared nor removed
still fails `undeclared-covered-identifier`; without the flag that refusal's
reason hints that a criterion removed by amend needs `--criteria-state`.
`record` is not compared against anything: the body on stdin does not name its
spec. The file is opened once with `O_NOFOLLOW` (a symlink at the path is
refused), must be a regular file of at most 1 MiB, and only identifiers that
match the grammar above are ever echoed. It is read after the body's criteria
are parsed and before the ledger is read, and its `declared` list must equal
the body's declared criteria in order, with no identifier also in `removed`.

A `reason:` line printed to stderr may echo raw ledger prose read from the
spec body. It is for a human reading stderr and is never persisted — only the
bounded `reason-code:` token below it may be copied into a record, a task
body, or a commit message.

Exit codes:
    0  derived cleanly — the token block above is on stdout.
    1  integrity violation — a `covers` or `partially covers` token names an
       identifier the spec does not declare under `## Acceptance Criteria`
       (`reason-code: undeclared-covered-identifier`).
    2  fail-closed — empty or non-UTF-8 stdin; no `## Acceptance Criteria`
       heading; a spec declaring zero criterion identifiers under that
       heading (reuses `covers_gate.py`'s
       `reason-code: zero-criterion-identifiers`); a second unmasked
       `## Acceptance Criteria` heading (reuses `covers_gate.py`'s
       `reason-code: duplicate-acceptance-criteria-heading`); a second
       unmasked `## Slices` heading
       (`reason-code: duplicate-slices-heading`); or a `covers` or
       `partially covers` token that does not parse as an identifier list
       (`reason-code: malformed-coverage-token`); a
       `## Follow-ups` section that does not parse, or carries a second
       unmasked heading (`reason-code: malformed-followups-section`, the
       parser's own code on stderr — the operator repairs the section by a
       direct edit, then re-runs); with `--criteria-state`, a
       state file that is unreadable, a symlink, not a regular file, over
       1 MiB, not JSON, or not the shape above
       (`reason-code: malformed-criteria-state`); or a state whose `declared`
       list differs from the body's, whose `removed` list intersects its
       `declared` list, or that marks an undeclared identifier `reopened` or
       `closed` (`reason-code: criteria-state-contradicts-body`).
       NEVER exits 0 when the derivation could not be certified.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import NamedTuple

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from covers_gate import (  # noqa: E402
    _COMMONMARK_LINE_RE,
    _ZERO_CRITERIA_REASON_CODE,
    DuplicateHeadingError,
    _find_unique_heading,
    _mask_fenced_lines,
    parse_covers,
    parse_criteria,
)
from followups import FollowupsError, parse_followups  # noqa: E402
from waiting import WaitingParseError, parse_waiting  # noqa: E402

# Stdout line keys: `STDOUT_LINE_KEYS` always, `CRITERIA_STATE_LINE_KEYS` only with
# `--criteria-state`. A consumer derives the output grammar from these.
STDOUT_LINE_KEYS = (
    "criteria",
    "covered",
    "candidates",
    "partial",
    "waiting",
    "entries-open",
    "entries-awaiting-operator",
    "entries-folded",
    "complete-eligible",
)
CRITERIA_STATE_LINE_KEYS = ("void", "closed", "closed-uncounted")
VOID_REMOVED_ANNOTATION = "removed by amend"
VOID_REOPENED_ANNOTATION = "reopened by amend"

_SLICES_HEADING = "## Slices"
_SLICES_HEADING_RE = re.compile(r"^## Slices$", re.IGNORECASE)
_LEDGER_BULLET_RE = re.compile(r"^- ")
_LEDGER_NONCANONICAL_MARKER_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s")
_LEDGER_TRAILING_PAREN_RE = re.compile(r"\(([^()]*)\)\s*$")
_LEDGER_FIELDS_RE = re.compile(r"^`task/[^`]+`, closed [^,]+(?:, covers (?P<covers>.+))?$")
_LEDGER_PARTIAL_SPLIT_RE = re.compile(r", partially covers (?P<partial>.+)$")
_LEDGER_TASK_ID_RE = re.compile(r"^`task/([^`]+)`")

_UNDECLARED_REASON_CODE = "undeclared-covered-identifier"
_MALFORMED_TOKEN_REASON_CODE = "malformed-coverage-token"
_DUPLICATE_SLICES_HEADING_REASON_CODE = "duplicate-slices-heading"
_MALFORMED_CRITERIA_STATE_REASON_CODE = "malformed-criteria-state"
_CRITERIA_STATE_CONTRADICTS_BODY_REASON_CODE = "criteria-state-contradicts-body"
_MALFORMED_WAITING_REASON_CODE = "malformed-waiting-section"
_MALFORMED_FOLLOWUPS_REASON_CODE = "malformed-followups-section"

_CRITERIA_STATE_MAX_BYTES = 1024 * 1024
_CRITERIA_STATE_REQUIRED_KEYS = frozenset({"record", "declared", "removed"})
_CRITERIA_STATE_KEYS = _CRITERIA_STATE_REQUIRED_KEYS | {"reopened", "closed"}
_SNAPSHOT_TASK_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
_CRITERION_ID_RE = re.compile(r"AC[1-9][0-9]{0,8}")
_DECLARED_ID_RE = re.compile(r"AC\d+")


class UndeclaredCoverageError(ValueError):
    """A ledger coverage token names an identifier the spec never declares."""


class MalformedCoverageTokenError(ValueError):
    """A ledger coverage token does not parse as an ACn identifier list."""


class LedgerEntry(NamedTuple):
    """One canonical `## Slices` bullet, as `parse_ledger_entries` reports
    it: `task_id` (the bare identifier inside `` `task/<id>` ``), `covers`
    and `partial` (each an ordered list of ACn identifiers — empty when the
    entry carries neither field), and `start_line`/`end_line` (1-indexed,
    inclusive, spanning the bullet's own line through the last line this
    entry folded in) — enough for a caller to name the offending source
    line without re-parsing the spec body itself."""

    task_id: str
    covers: list[str]
    partial: list[str]
    start_line: int
    end_line: int


def _err(msg: str) -> None:
    print(f"candidate-set: {msg}", file=sys.stderr)


def _iter_ledger_entries(lines: list[str], fenced: list[bool], start: int):
    """Yield `(kind, block_lines)` for every top-level marker-opened block
    within the `## Slices` section beginning at `start` — a canonical `- `
    bullet or a non-canonical marker line (indented, `* `, or numbered),
    each spanning from its own opening line up to (but not including) the
    next top-level marker, a `##` heading, or the end of the section.
    `block_lines` is every unmasked line in that span as `(line_index,
    line_text)` pairs, in document order, blank lines included — the
    opening bullet or marker line is always `block_lines[0]`.

    This is the one walk: `parse_ledger` and `parse_ledger_entries` both
    call it rather than each re-deriving where one block ends and the next
    begins, so the two can never disagree about that. Which of a block's
    lines actually belong to the *entry* — every one of them, unconditionally
    (`parse_ledger`'s join, which is what lets unmarked trailing prose or a
    torn/interleaved concurrent append merge into the entry above it), or
    only the bullet plus its own indented continuations
    (`parse_ledger_entries`'s join, which does not) — is each consumer's own
    decision over this same raw span; it is not decided here.
    """
    n = len(lines)
    i = start
    current: list[tuple[int, str]] | None = None
    current_kind: str | None = None
    while i < n:
        if fenced[i]:
            i += 1
            continue
        line = lines[i]
        if line.startswith("## "):
            break
        if _LEDGER_BULLET_RE.match(line):
            if current is not None:
                yield current_kind, current
            current = [(i, line)]
            current_kind = "canonical"
            i += 1
            continue
        if _LEDGER_NONCANONICAL_MARKER_RE.match(line):
            if current is not None:
                yield current_kind, current
            current = [(i, line)]
            current_kind = "noncanonical"
            i += 1
            continue
        if current is None:
            i += 1
            continue
        current.append((i, line))
        i += 1
    if current is not None:
        yield current_kind, current


def parse_ledger(
    spec_body: str, criteria: list[str]
) -> tuple[list[str], list[str], bool]:
    """Return (fully covered identifiers, partially covered identifiers,
    eligible) — both identifier lists in first-seen order.

    A ledger entry begins at a top-level `- ` bullet within `## Slices` and
    continues through its continuation lines until the next entry begins,
    another marker line is seen, or the section ends — an entry is scored as
    a whole, never one physical line at a time, so a value claim that wraps
    across several physical lines (the stored ledger shape) is assembled
    before its trailing parenthetical is read. That same assembly means
    unmarked prose trailing a valid entry (an operator note, a stray
    sub-heading) is folded into it as if it were a continuation line, which
    breaks that entry's own trailing-parenthetical match and drops its
    coverage. The same fold can also re-attribute a coverage token instead
    of dropping it: two entries torn and interleaved by concurrent appends
    merge the same way, and the trailing-parenthetical regex reads only the
    last parenthetical in the merged text, so a token one entry actually
    wrote can surface as belonging to a different entry the merge left in
    front of it — fail-closed (no coverage is invented), not fabrication-
    proof at the per-entry level, and worth knowing before tightening this
    rule further. `parse_ledger_entries` is the sibling accessor that does
    not fold this way, so a torn/interleaved pair surfaces there as two
    distinct entries instead.

    `eligible` is True only when every entry found carries a coverage token
    and every non-blank line in the section either belongs to a canonical
    entry (its bullet or a continuation line) or is blank. A line that reads
    as an attempted ledger entry but does not match the canonical `- `
    bullet — indented, marked `* `, or numbered (`1.`, `2)`) — is exactly
    such content: the bullet regex misses it, so it never becomes an entry,
    but its presence still makes the coverage union unverifiable and is
    fail-closed here rather than silently ignored, whether it appears before
    the first canonical entry, between two entries, or after the last one.
    A spec with no `## Slices` section, or one with no ledger entries, is an
    empty ledger: no coverage, eligible.

    An entry's `partially covers` field is split off the joined entry text
    before `_LEDGER_FIELDS_RE` (which owns only the `covers` field) is
    applied to what remains — an optional group appended to that pattern
    instead would let its greedy `covers` match swallow a trailing
    `partially covers` field rather than stopping before it. Full coverage
    wins over partial for the same identifier regardless of which line
    carries which: the returned `partial` list is filtered against the final
    fully covered set after every entry has been scored, so the result is
    order-free across the ledger.

    Raises UndeclaredCoverageError if a `covers` or `partially covers` token
    names an identifier not in `criteria`, or MalformedCoverageTokenError if
    either does not parse as an ACn identifier list.
    """
    covered, partial, eligible, _, _ = parse_ledger_voiding(spec_body, criteria, frozenset())
    return covered, partial, eligible


def parse_ledger_voiding(
    spec_body: str,
    criteria: list[str],
    removed: frozenset[str],
    reopened: dict[str, list[str]] | None = None,
    closed: frozenset[str] = frozenset(),
    credited: frozenset[str] = frozenset(),
) -> tuple[list[str], list[str], bool, list[tuple[str, str]], list[str]]:
    """`parse_ledger` with every `covers`/`partially covers` token voided that
    names an identifier in `removed`, or a `reopened` identifier whose entry's
    task id is in that identifier's snapshot: dropped from the covered and
    partial sets, not checked against `criteria`, and returned as the fourth
    element (`(identifier, annotation)` pairs, deduplicated, numeric order). A
    voided token still counts as the entry's coverage token, so it never
    changes `eligible`. A `closed` identifier that any live token names, in
    either field, is added to the covered set and returned, in numeric order,
    as the fifth element.

    A ledger line in the canonical four-field shape (`task/<id>`, `closed
    <date>`, no coverage token) does not make `eligible` false when its own
    task id is in `credited` — the task ids that follow-up entries record as
    `done by`. A line of any other shape earns no credit."""
    reopened = reopened or {}
    lines = _COMMONMARK_LINE_RE.split(spec_body)
    fenced = _mask_fenced_lines(lines)

    start = _find_unique_heading(
        lines, fenced, _SLICES_HEADING_RE, _SLICES_HEADING, _DUPLICATE_SLICES_HEADING_REASON_CODE
    )
    if start is None:
        return [], [], True, [], []

    # Insertion-ordered sets: a dict keeps first-seen order while making the
    # repeat check O(1), so neither list needs a parallel `seen` set beside it.
    covered: dict[str, None] = {}
    partial: dict[str, None] = {}
    voided: dict[str, str] = {}
    named: set[str] = set()
    eligible = True

    def _parse_field(value: str, task_id: str | None) -> list[str]:
        try:
            identifiers = parse_covers(value, flag="ledger coverage token")
        except ValueError as e:
            raise MalformedCoverageTokenError(str(e)) from e
        live = []
        for identifier in identifiers:
            if identifier in removed:
                voided[identifier] = VOID_REMOVED_ANNOTATION
            elif identifier not in criteria:
                raise UndeclaredCoverageError(identifier)
            elif task_id is not None and task_id in reopened.get(identifier, ()):
                voided[identifier] = VOID_REOPENED_ANNOTATION
            else:
                named.add(identifier)
                live.append(identifier)
        return live

    for kind, block_lines in _iter_ledger_entries(lines, fenced, start):
        if kind == "noncanonical":
            eligible = False
            continue
        text = " ".join(line.strip() for _, line in block_lines if line.strip())
        paren = _LEDGER_TRAILING_PAREN_RE.search(text)
        if paren is None:
            eligible = False
            continue
        paren_text = paren.group(1)
        task_match = _LEDGER_TASK_ID_RE.match(paren_text)
        task_id = task_match.group(1) if task_match else None
        partial_match = _LEDGER_PARTIAL_SPLIT_RE.search(paren_text)
        if partial_match is not None:
            partial_value = partial_match.group("partial")
            head = paren_text[: partial_match.start()]
        else:
            partial_value = None
            head = paren_text
        fields = _LEDGER_FIELDS_RE.match(head)
        if fields is None:
            eligible = False
            continue
        if fields.group("covers") is None and partial_value is None:
            if task_id not in credited:
                eligible = False
            continue
        if fields.group("covers") is not None:
            covered.update(dict.fromkeys(_parse_field(fields.group("covers"), task_id)))
        if partial_value is not None:
            partial.update(dict.fromkeys(_parse_field(partial_value, task_id)))

    counted = sorted(closed & named, key=lambda i: int(i[2:]))
    covered.update(dict.fromkeys(counted))
    return (
        list(covered),
        [i for i in partial if i not in covered],
        eligible,
        [(i, voided[i]) for i in sorted(voided, key=lambda i: int(i[2:]))],
        counted,
    )


def _select_structured_span(
    block_lines: list[tuple[int, str]]
) -> list[tuple[int, str]]:
    """From a canonical block's raw lines (the bullet's own line first, then
    every following unmasked line up to the next top-level marker or the
    end of the section, blanks included), select the subset that forms one
    un-merged ledger entry for `parse_ledger_entries`: the bullet's own
    line, plus every immediately indented continuation line — including one
    reached across a run of blank lines, per CommonMark's loose-list rule,
    exactly as a wrapped value claim's continuation is not ended by the
    blank line separating it from its trailing parenthetical.

    The first non-blank, non-indented line ends the span here instead of
    being folded in — this is the one difference from `parse_ledger`'s own
    join. That keeps such a line out of *this* entry's own fields, but it
    does not make the line visible anywhere: a torn/interleaved concurrent
    append (or ordinary unmarked trailing prose) that itself opens with a
    top-level marker becomes its own block and so its own entry here, the
    same as any other canonical bullet; one that opens with neither — plain
    prose continuing the sentence above it, carrying no marker of its own —
    is simply excluded from every entry's span, contributing no entry at
    all to this accessor's result. `parse_ledger`'s wider join still folds
    that second case into the entry above it, reading its trailing
    parenthetical as that entry's own. This accessor's structural view alone
    does not surface it — a caller that must catch it walks the same raw
    blocks separately (see `find_unclaimed_ledger_lines`).

    The blank-run lookahead below computes each run's end index `j` once
    and reuses it for every line in that run, rather than rescanning the
    remaining run from a fresh inner loop at every `k` — the same run would
    otherwise be rescanned once per blank line it contains, making the walk
    quadratic in the run's length for no behavioral difference: `j` (and so
    whether the run leads to an indented continuation) does not change as
    `k` advances through blanks that are already known to precede it.
    """
    n = len(block_lines)
    selected = [block_lines[0]]
    k = 1
    while k < n:
        idx, line = block_lines[k]
        if not line.strip():
            j = k + 1
            while j < n and not block_lines[j][1].strip():
                j += 1
            if j < n and block_lines[j][1][:1] in (" ", "\t"):
                selected.extend(block_lines[k:j])
                k = j
                continue
            break
        if line[:1] in (" ", "\t"):
            selected.append(block_lines[k])
            k += 1
            continue
        break
    return selected


def _parse_entry_fields(text: str) -> tuple[str, list[str], list[str]] | None:
    """Extract `(task_id, covers, partial)` from one joined ledger-entry
    text, or None if it does not end in a `` `task/<id>` `` trailing
    parenthetical whose bare identifier this can read. Shares
    `_LEDGER_TRAILING_PAREN_RE`, `_LEDGER_PARTIAL_SPLIT_RE`, and
    `_LEDGER_FIELDS_RE` with `parse_ledger` — the same field grammar, read
    with no criteria list to check identifiers against, so a malformed
    `covers` or `partially covers` token still raises via the shared
    `parse_covers`, while an identifier `parse_ledger` would reject as
    undeclared is reported here exactly as written."""
    paren = _LEDGER_TRAILING_PAREN_RE.search(text)
    if paren is None:
        return None
    paren_text = paren.group(1)
    task_match = _LEDGER_TASK_ID_RE.match(paren_text)
    if task_match is None:
        return None
    task_id = task_match.group(1)
    partial_match = _LEDGER_PARTIAL_SPLIT_RE.search(paren_text)
    if partial_match is not None:
        partial_value = partial_match.group("partial")
        head = paren_text[: partial_match.start()]
    else:
        partial_value = None
        head = paren_text
    fields = _LEDGER_FIELDS_RE.match(head)
    covers_value = fields.group("covers") if fields else None
    covers = parse_covers(covers_value, flag="ledger coverage token") if covers_value else []
    partial = parse_covers(partial_value, flag="ledger coverage token") if partial_value else []
    return task_id, covers, partial


def parse_ledger_entries(spec_body: str) -> list[LedgerEntry]:
    """Sibling accessor to `parse_ledger`, sharing its exact block-splitting
    walk via `_iter_ledger_entries`. Returns one `LedgerEntry` per canonical
    `## Slices` bullet, in document order — the per-entry structure
    `parse_ledger`'s merged `(covered, partial, eligible)` triple cannot
    express.

    Unlike `parse_ledger`, which joins a bullet with every subsequent
    non-blank line up to the next top-level marker regardless of
    indentation, this accessor joins a bullet only with its own indented
    continuation lines (see `_select_structured_span`). That is the one
    difference between the two joins, and it is what makes a torn or
    interleaved concurrent append — two entries `parse_ledger`'s own merge
    reads as one — surface here as two distinct entries instead.

    Skips a non-canonical marker block (indented / `* ` / numbered) and any
    canonical entry whose own span does not end in a readable
    `` `task/<id>` `` parenthetical — neither raises; they simply contribute
    no entry. A `covers` or `partially covers` field naming a malformed
    identifier list still raises MalformedCoverageTokenError, via the same
    `parse_covers` `parse_ledger` uses; this accessor takes no criteria list
    and so never raises UndeclaredCoverageError — that check stays
    `parse_ledger`'s alone.

    A spec with no `## Slices` section, an empty one, or one containing only
    non-canonical marker lines yields an empty list without raising — the
    same fail-closed-by-omission posture `parse_ledger` takes on the same
    inputs. Every fenced code block and every HTML comment stays invisible
    to this walk, exactly as it does to `parse_ledger`'s.

    `start_line`/`end_line` on each entry are 1-indexed and inclusive.
    """
    lines = _COMMONMARK_LINE_RE.split(spec_body)
    fenced = _mask_fenced_lines(lines)

    start = _find_unique_heading(
        lines, fenced, _SLICES_HEADING_RE, _SLICES_HEADING, _DUPLICATE_SLICES_HEADING_REASON_CODE
    )
    if start is None:
        return []

    entries: list[LedgerEntry] = []
    for kind, block_lines in _iter_ledger_entries(lines, fenced, start):
        if kind != "canonical":
            continue
        selected = _select_structured_span(block_lines)
        text = " ".join(line.strip() for _, line in selected if line.strip())
        parsed = _parse_entry_fields(text)
        if parsed is None:
            continue
        task_id, covers, partial = parsed
        start_line = selected[0][0] + 1
        end_line = max(i for i, entry_line in selected if entry_line.strip()) + 1
        entries.append(LedgerEntry(task_id, covers, partial, start_line, end_line))
    return entries


def find_unclaimed_ledger_lines(spec_body: str) -> list[int]:
    """Return the 1-indexed physical line numbers, in document order, of
    every non-blank `## Slices` line that `_iter_ledger_entries` folds into a
    canonical block yet `_select_structured_span` excludes from that block's
    own structured span — the exact content `parse_ledger_entries` never
    sees but `parse_ledger`'s wider join still folds into the entry above it,
    reading its trailing parenthetical as that entry's own (see
    `_select_structured_span`'s docstring for the asymmetry this closes).

    Shares `_iter_ledger_entries` with both `parse_ledger` and
    `parse_ledger_entries` rather than re-deriving where one block ends and
    the next begins, so this can never disagree with either about that. A
    non-canonical marker block (indented / `* ` / numbered) contributes no
    lines here: it never enters a canonical entry's block in the first
    place, so `parse_ledger` never folds it into one either.

    Empty when the document has no `## Slices` section, no ledger entries,
    or every canonical entry's block is exactly its own structured span —
    the common case. Raises DuplicateHeadingError on a second unmasked
    `## Slices` heading, the same as `parse_ledger` and `parse_ledger_entries`.
    """
    lines = _COMMONMARK_LINE_RE.split(spec_body)
    fenced = _mask_fenced_lines(lines)

    start = _find_unique_heading(
        lines, fenced, _SLICES_HEADING_RE, _SLICES_HEADING, _DUPLICATE_SLICES_HEADING_REASON_CODE
    )
    if start is None:
        return []

    unclaimed: list[int] = []
    for kind, block_lines in _iter_ledger_entries(lines, fenced, start):
        if kind != "canonical":
            continue
        selected_indices = {idx for idx, _ in _select_structured_span(block_lines)}
        for idx, line in block_lines:
            if idx not in selected_indices and line.strip():
                unclaimed.append(idx + 1)
    return unclaimed


def credited_task_ids(spec_body: str) -> frozenset[str]:
    """Task ids that follow-up entries record as `done by task/<id>`. A section
    that does not parse grants no credit: the ledger then reads exactly as it
    would without the section."""
    try:
        entries = parse_followups(spec_body)
    except (FollowupsError, DuplicateHeadingError):
        return frozenset()
    return frozenset(
        e.status_detail.removeprefix("task/")
        for e in entries
        if e.status_kind == "done" and e.status_detail
    )


class CriteriaStateError(ValueError):
    """The `--criteria-state` file is unreadable or not the documented shape."""


def _is_declared_list(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(v, str) and _DECLARED_ID_RE.fullmatch(v) for v in value
    )


def _is_unique_list(value: object, is_item) -> bool:
    return (
        isinstance(value, list)
        and all(is_item(v) for v in value)
        and len(set(value)) == len(value)
    )


def _is_canonical_id(value: object) -> bool:
    return isinstance(value, str) and _CRITERION_ID_RE.fullmatch(value) is not None


def _is_snapshot_task_id(value: object) -> bool:
    return isinstance(value, str) and _SNAPSHOT_TASK_ID_RE.fullmatch(value) is not None


def _is_removed_list(value: object) -> bool:
    return _is_unique_list(value, _is_canonical_id)


def _is_reopened(value: object) -> bool:
    return (
        isinstance(value, dict)
        and bool(value)
        and all(
            _is_canonical_id(k) and _is_unique_list(v, _is_snapshot_task_id)
            for k, v in value.items()
        )
    )


def _is_closed(value: object) -> bool:
    return bool(value) and _is_removed_list(value)


def load_criteria_state(
    path: str,
) -> tuple[list[str], list[str], dict[str, list[str]], list[str]]:
    """Return `(declared, removed, reopened, closed)` from the `lore record
    criteria` JSON at `path`; the last two are `{}` / `[]` when the file omits
    them. Opens the path exactly once, refusing a symlink (`O_NOFOLLOW`) and
    anything but a regular file of at most `_CRITERIA_STATE_MAX_BYTES`; raises
    CriteriaStateError, whose message never carries file content."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
    except OSError as e:
        raise CriteriaStateError(f"cannot open the state file: {e.strerror}") from e
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise CriteriaStateError("the state path is not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as f:
            raw = f.read(_CRITERIA_STATE_MAX_BYTES + 1)
    except OSError as e:
        raise CriteriaStateError(f"cannot read the state file: {e.strerror}") from e
    finally:
        os.close(fd)
    if len(raw) > _CRITERIA_STATE_MAX_BYTES:
        raise CriteriaStateError("the state file is over 1 MiB")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as e:
        raise CriteriaStateError("the state file is not valid UTF-8 JSON") from e
    if (
        not isinstance(data, dict)
        or not _CRITERIA_STATE_REQUIRED_KEYS <= set(data)
        or not set(data) <= _CRITERIA_STATE_KEYS
    ):
        raise CriteriaStateError(
            "the state file must be an object with the keys record, declared, removed "
            "and optionally reopened, closed"
        )
    if not isinstance(data["record"], str):
        raise CriteriaStateError("the state file's record must be a string")
    if not _is_declared_list(data["declared"]) or not _is_removed_list(data["removed"]):
        raise CriteriaStateError(
            "the state file's declared must be a list of ACn identifiers and its removed "
            "a list of unique canonical ACn identifiers"
        )
    reopened = data.get("reopened", {})
    closed = data.get("closed", [])
    if "reopened" in data and not _is_reopened(reopened):
        raise CriteriaStateError(
            "the state file's reopened must be a non-empty object from canonical ACn "
            "identifiers to lists of unique task ids"
        )
    if "closed" in data and not _is_closed(closed):
        raise CriteriaStateError(
            "the state file's closed must be a non-empty list of unique canonical ACn identifiers"
        )
    if (set(reopened) & set(closed)) or (set(reopened) | set(closed)) & set(data["removed"]):
        raise CriteriaStateError(
            "the state file marks an identifier as both reopened and closed, or as marked "
            "and removed"
        )
    return data["declared"], data["removed"], reopened, closed


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="candidate_set.py",
        description=(
            "Derive a spec's candidate set and termination eligibility from the spec body "
            "on stdin: lore record show spec/<name> | candidate_set.py"
        ),
    )
    parser.add_argument(
        "--criteria-state",
        metavar="PATH",
        help=(
            "JSON printed by `lore record criteria spec/<name>`; ledger coverage of a "
            "criterion it lists as removed, or as reopened for a snapshot task, is void, "
            "and the `void:`, `closed:` and `closed-uncounted:` lines are printed"
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = _parse_args(argv)

    try:
        spec_body = sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError as e:
        _err(f"spec body on stdin is not valid UTF-8: {e}")
        return 2
    if not spec_body.strip():
        _err("spec body on stdin is empty")
        return 2

    try:
        criteria = parse_criteria(spec_body)
    except DuplicateHeadingError as e:
        _err(f"reason: {e}")
        _err(f"reason-code: {e.reason_code}")
        return 2
    except ValueError as e:
        _err(str(e))
        _err("failing closed — cannot derive a candidate set without a criteria list")
        return 2

    if not criteria:
        _err(
            "reason: spec declares no criterion identifiers under "
            "'## Acceptance Criteria' — this is the legacy shape a spec predating "
            "the **ACn.** convention carries"
        )
        _err(f"reason-code: {_ZERO_CRITERIA_REASON_CODE}")
        return 2

    removed: frozenset[str] = frozenset()
    reopened: dict[str, list[str]] = {}
    closed: list[str] = []
    if args.criteria_state is not None:
        try:
            state_declared, state_removed, state_reopened, state_closed = load_criteria_state(
                args.criteria_state
            )
        except CriteriaStateError as e:
            _err(f"reason: {e}")
            _err(f"reason-code: {_MALFORMED_CRITERIA_STATE_REASON_CODE}")
            return 2
        if (
            state_declared != criteria
            or set(state_removed) & set(state_declared)
            or (set(state_reopened) | set(state_closed)) - set(state_declared)
        ):
            _err(
                "reason: the criteria state's declared list differs from the spec body's, "
                "lists a declared criterion as removed, or marks an undeclared criterion "
                "as reopened or closed — the state file is stale or belongs to another spec"
            )
            _err(f"reason-code: {_CRITERIA_STATE_CONTRADICTS_BODY_REASON_CODE}")
            return 2
        removed = frozenset(state_removed)
        reopened = state_reopened
        closed = state_closed

    try:
        covered, partial, eligible, voided, closed_counted = parse_ledger_voiding(
            spec_body, criteria, removed, reopened, frozenset(closed), credited_task_ids(spec_body)
        )
    except DuplicateHeadingError as e:
        _err(f"reason: {e}")
        _err(f"reason-code: {e.reason_code}")
        return 2
    except MalformedCoverageTokenError as e:
        _err(f"reason: {e}")
        _err(f"reason-code: {_MALFORMED_TOKEN_REASON_CODE}")
        return 2
    except UndeclaredCoverageError as e:
        hint = (
            ""
            if args.criteria_state is not None
            else " (if an amend removed a criterion the ledger still names, pass "
            "--criteria-state with the output of `lore record criteria`)"
        )
        _err(f"reason: ledger names an identifier the spec does not declare: {e}{hint}")
        _err(f"reason-code: {_UNDECLARED_REASON_CODE}")
        return 1

    try:
        entries = parse_waiting(spec_body)
    except WaitingParseError as e:
        _err(f"reason: the spec's `## Waiting` section is not readable ({e.code})")
        _err(f"reason-code: {_MALFORMED_WAITING_REASON_CODE}")
        return 2
    waiting_ids = {e.criterion_id for e in entries if e.status == "waiting"}
    waiting = [c for c in criteria if c in waiting_ids]
    if waiting_ids:
        eligible = False

    try:
        followups = parse_followups(spec_body)
    except (FollowupsError, DuplicateHeadingError) as e:
        _err(f"reason: the spec's `## Follow-ups` section is not readable ({e.reason_code})")
        _err(f"reason-code: {_MALFORMED_FOLLOWUPS_REASON_CODE}")
        return 2
    entries_open = [e.id for e in followups if e.status_kind == "open" and not e.awaits_operator]
    entries_awaiting = [e.id for e in followups if e.awaits_operator]
    entries_folded = [e.id for e in followups if e.status_kind == "folded"]
    if entries_open or entries_awaiting or entries_folded:
        eligible = False

    candidates = [c for c in criteria if c not in covered and c not in waiting_ids]

    values = (
        ", ".join(criteria),
        ", ".join(covered) if covered else "none",
        ", ".join(candidates) if candidates else "none",
        ", ".join(partial) if partial else "none",
        ", ".join(waiting) if waiting else "none",
        ", ".join(entries_open) if entries_open else "none",
        ", ".join(entries_awaiting) if entries_awaiting else "none",
        ", ".join(entries_folded) if entries_folded else "none",
        "yes" if eligible else "no",
    )
    for key, value in zip(STDOUT_LINE_KEYS, values, strict=True):
        print(f"{key}: {value}")
    if args.criteria_state is not None:
        void_key, closed_key, uncounted_key = CRITERIA_STATE_LINE_KEYS
        uncounted = sorted(set(closed) - set(closed_counted), key=lambda i: int(i[2:]))
        print(f"{void_key}: {', '.join(f'{i} ({why})' for i, why in voided) if voided else 'none'}")
        print(f"{closed_key}: {', '.join(closed_counted) if closed_counted else 'none'}")
        print(f"{uncounted_key}: {', '.join(uncounted) if uncounted else 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
