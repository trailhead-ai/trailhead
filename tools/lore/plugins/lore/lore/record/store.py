"""Reusable record write library for the lore vault.

This module is the **single importable write API** into the vault — no argv/stdout
coupling, so a bulk migration calls it per-record exactly as the
``lore record`` CLI does. Every write keeps three artifacts consistent:

  - ``<vault>/<kind>/<name>.md``   — the markdown body, verbatim (modulo fence
    neutralization).
  - ``<vault>/<kind>/<name>.json`` — the JSON sidecar, pretty-printed + sorted-key.
  - one derived SQLite index row    — a cached projection (``index_store``).

**Text-wins / index-derived.** The
git-tracked text files are the source of truth; the index is a derived projection
that ``lore reindex`` rebuilds. On any partial failure the text on disk wins — we
never roll back a durable body/sidecar to satisfy the index. So
``validate_and_write`` writes the text *first* (atomically), then updates the
index; if the index update raises, the text is already durable and the exception
propagates with the text intact (the caller's ``reindex`` reconciles).

**Validation lives in ``record_model``, not here.** ``validate_and_write`` calls the pure
``record_model.validate`` (it returns ``(normalized, errors)`` and never raises).
On non-empty ``errors`` we raise :class:`RecordValidationError` carrying those
messages and write nothing. We do not re-implement validation.

**Provenance posture.** ``created-by``/``updated-by`` are
written from :func:`resolve_committer_email` — ``$LORE_EMAIL`` then
``git config --global --includes user.email`` (``[include]``/``[includeIf]``
directives are followed) — which is **deterministic, not cwd-dependent**
(a repo-local ``user.email`` override cannot change the stamped value). An empty
email is a **hard error** (:class:`ProvenanceError`): we write nothing,
because a placeholder would silently pollute provenance. ``*-by`` is
**self-asserted, spoofable provenance PII** — it is written
for humans and **nothing keys trust on it**; it is never an authz/authn signal.

**Atomic write.** Bodies and sidecars land via
:func:`write_temp_then_rename` — write a sibling temp file, ``fsync``, then
``os.replace`` it onto the target. A crash before the rename leaves only the temp
file (or nothing), never a half-written target. ``os.replace`` always succeeds by
clobbering; a create never lands on an occupied stem in the first place because
:func:`place_record` resolves a free stem (``-2``/``-3`` suffix on collision)
before the write.

**Fence neutralization.** The injection fence token is the literal
``<external-memory …>`` / ``</external-memory>`` pair (the output-wrapping
contract). Write-time neutralization is the structural backstop: a body can never
land a *live* fence on disk, even via a future ``--diff`` path.

**Pair write.** ``validate_and_write`` (and ``lore resolve``'s settle) write a
record's body and sidecar through :func:`journal.write_pair`: an undo journal makes
the two renames one unit, and the next lore operation on the vault rolls back a
crashed one. See ``record.journal`` for the mechanism, the rollback path, and what
the guarantee does and does not cover (a concurrent lock-free reader can see the
window between the two renames). ``write_temp_then_rename``
remains the single-file primitive; ``move_record``'s cross-vault copy keeps its
two renames.

**Move safety.** :func:`move_record` copies the new artifacts →
repoints the index → deletes the old copy **in that order**. A crash after the
index repoint but before the old delete leaves a stranded old artifact whose ID
the index no longer resolves — the *safe* direction (no data loss; the new copy is
durable and indexed), self-healing via ``lore reindex``. Callers holding the old
ID must re-read.

**Append-only amendment history.** A sidecar's ``change-history`` only grows:
:func:`validate_stamp_neutralize` — the pre-write step every sidecar writer runs
(``validate_and_write``, the scope-relocation update and rename before
``move_record``, and ``lore resolve``'s settle) — calls
:func:`check_change_history_append_only` and raises
:class:`RecordValidationError` when a prior list is not an order-preserving
subsequence of the new one, before any file is touched. The prior is the stored
sidecar, read under the vault write lock; ``prior_histories`` overrides it for
``lore resolve``, which passes both sides' histories. ``lore vault reformat`` and
the session store never change the field.

**Amendment diffs.** :func:`make_unified_diff` produces the ``diff`` string stored
in a sidecar ``change-history`` entry (see ``record.model`` for the field's
contract); it is the exact inverse of :func:`apply_unified_diff`.

Pure stdlib (``json``, ``sqlite3`` via ``index_store``, ``os``/``pathlib``,
``subprocess`` for git identity, ``datetime``).
"""

from __future__ import annotations

import difflib
import hashlib
import io
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple, Optional

from .. import locking
from ..confine import realpath_is_descendant
from ..search import index as index_store
from ..vault import vault as vault_mod
from . import criteria as criteria_mod
from . import journal
from . import model as record_model
from . import sidecar as sidecar_format

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

# The record ID is the vault-relative ``<kind>/<name>`` path. Vault
# qualification (a vault token prefix) is a future multi-vault concern; today the
# active vault is implicit, so a plain str suffices.
RecordId = str


class RecordLocation(NamedTuple):
    """A resolved write target: the vault root, kind, slugged name, and ID.

    ``record_id`` is the vault-relative ``<kind>/<name>``. ``body_path`` and
    ``sidecar_path`` are the absolute on-disk paths for the ``.md`` / ``.json``
    pair.
    """

    vault_root: str
    kind: str
    name: str
    record_id: RecordId
    body_path: Path
    sidecar_path: Path


# ---------------------------------------------------------------------------
# Typed errors
# ---------------------------------------------------------------------------


class RecordStoreError(Exception):
    """Base class for record_store write errors."""


class ProvenanceError(RecordStoreError):
    """Empty committer email — provenance is required and cannot be defaulted."""


class RecordValidationError(RecordStoreError):
    """Sidecar failed validation; carries the ordered validation error messages."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors) if errors else "validation failed")


class RecordNotFoundError(RecordStoreError):
    """The record ID does not resolve to an on-disk record."""


class InvalidRecordIdError(RecordStoreError):
    """The RECORD_ID is malformed or would escape the vault root.

    A RECORD_ID is a vault-relative ``<kind>/<name>`` path. Any ``..`` segment,
    absolute component, NUL byte, or empty part is rejected here — the same
    confinement enforced for ``blob`` paths, applied symmetrically to every
    RECORD_ID-bearing op (``update``/``delete``) so a crafted ID cannot read,
    overwrite, or unlink ``.md``/``.json`` files outside the active vault.
    """


class DiffRejectError(RecordStoreError):
    """A unified diff is valid format but its context doesn't match the body.

    A *stale* diff: the structure parses, but one or more hunks' context/deletion
    lines do not match the current body verbatim (so the diff was generated from a
    different version of the body). On reject the on-disk body is byte-for-byte
    unchanged and NO index update happens.

    Attributes:
        original_body: the body exactly as received — byte-for-byte unmodified.
        rejected: list of ``(header, reason)`` pairs for each failing hunk, in a
            stable order, for the CLI's parseable one-line-per-hunk stderr output.
    """

    def __init__(self, original_body: str, rejected: list[tuple[str, str]]) -> None:
        self.original_body = original_body
        self.rejected = rejected
        super().__init__(
            f"{len(rejected)} hunk(s) rejected: " + "; ".join(f"{h}: {r}" for h, r in rejected)
        )


class DiffFormatError(RecordStoreError):
    """A unified diff string is structurally unparseable.

    Distinct from :class:`DiffRejectError` (valid format, stale context). Two known
    triggers:

      - ``difflib.unified_diff``'s **concatenated-no-newline** edge case: when BOTH
        the deleted and the inserted line lack a trailing newline it emits
        ``-old+new`` with no separator, and the embedded ``+`` is indistinguishable
        from content. The applier detects this via a hunk-count deficit and raises
        rather than guessing. Unreachable for well-formed lore bodies —
        :func:`write_temp_then_rename` always trailing-newlines — but handled
        safely.
      - A **bare hunk header** — a line starting with ``@@`` that does not carry
        the ``-old_start,old_count +new_start,new_count`` line ranges (e.g. a
        hand-authored or LLM-authored diff that omits them). Without a range the
        header fails :data:`_HUNK_HEADER_RE` and would otherwise be silently
        dropped by :func:`_parse_hunks` — producing a diff that parses to ZERO
        hunks and "applies" as a **silent no-op**: the caller sees the normal
        success exit and record ID with nothing actually written. Rejecting here
        turns that data-loss footgun into an explicit, named error instead.
    """


# ---------------------------------------------------------------------------
# Unified-diff applier (pure-stdlib decision rule)
# ---------------------------------------------------------------------------

# The two-phase applier: Phase 1 verifies EVERY hunk's context+deletion lines
# verbatim against ``body.splitlines(keepends=True)`` (verbatim comparison
# auto-detects CRLF-vs-LF and trailing-newline mismatches — the core safety
# invariant); if ANY hunk fails it raises :class:`DiffRejectError` with the body
# unmodified and runs NO Phase 2. Phase 2 (only if all hunks verified) applies in
# order tracking ``offset = Σ(new_count − old_count)`` of prior hunks so each hunk
# indexes the evolving result correctly. Verified against three adversarial cases
# (CRLF body, trailing-newline mismatch, adjacent hunks).

_HUNK_HEADER_RE = re.compile(r"^@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@")


class _Hunk(NamedTuple):
    """A single parsed unified-diff hunk (header + body lines with endings kept)."""

    header: str  # ``@@ -L,N +L,M @@`` rebuilt from the parsed ranges (for error reporting)
    old_start: int  # 1-based line number in the original body
    new_start: int  # 1-based line number in the patched body
    old_count: int
    new_count: int
    lines: list[str]  # hunk lines WITH leading marker AND original line ending


def _validate_hunk_counts(hunk: _Hunk) -> None:
    """Raise :class:`DiffFormatError` on a parsed-vs-header line-count deficit.

    A deficit indicates the concatenated-no-newline format ``difflib`` emits when
    both sides of a change lack a trailing newline (see :class:`DiffFormatError`).

    Note: the ``@@`` header counts are *advisory* — application is driven entirely
    by the parsed marker lines (Phase 1 verifies against the original body; Phase 2
    replaces using ``len(old_slice)``), so a lying or surplus header count cannot
    misdrive the apply. This check uses the counts only to detect the one ambiguous
    difflib format above; a surplus is harmless and intentionally not rejected.
    """
    old_seen = sum(1 for ln in hunk.lines if ln and ln[0] in (" ", "-"))
    new_seen = sum(1 for ln in hunk.lines if ln and ln[0] in (" ", "+"))
    if old_seen < hunk.old_count or new_seen < hunk.new_count:
        raise DiffFormatError(
            f"Hunk {hunk.header!r}: parsed {old_seen}/{hunk.old_count} old lines "
            f"and {new_seen}/{hunk.new_count} new lines — the diff appears to use "
            f"the concatenated-no-newline format difflib emits when both the "
            f"deleted and inserted lines lack a trailing newline, or a context "
            f"line is missing (a context line must begin with a space; an empty "
            f"line inside a hunk counts as a blank context line only while the "
            f"hunk is still open). Such a diff is ambiguous and cannot be applied "
            f"safely. Regenerate the diff from content with a trailing newline."
        )


def _parse_hunks(diff: str) -> list[_Hunk]:
    """Parse a unified diff into ``_Hunk`` objects, line endings kept verbatim.

    Uses ``diff.splitlines(keepends=True)`` so each hunk line retains its original
    line ending (``\\n`` / ``\\r\\n`` / none). File-header (``--- ``/``+++ ``) lines
    before the first hunk and between hunks are skipped; inside a hunk the header
    counts decide where the body ends, so a body line beginning ``-- `` or ``++ ``
    is kept. While a hunk is still open (parsed old or new count below the
    header's), a line that is empty apart from its line ending is a blank context
    line whose leading space was dropped, and is read as ``" "`` plus that line
    ending, as GNU patch does; once the counts are met an empty line is ignored.
    Raises :class:`DiffFormatError` on the concatenated-no-newline
    edge case (via :func:`_validate_hunk_counts`) and on a bare hunk header — see
    :class:`DiffFormatError` for both triggers.
    """
    hunks: list[_Hunk] = []
    current: Optional[_Hunk] = None
    # Running old/new line counts of *current*, so "is the hunk still open" is
    # O(1) per line. Only outside an open hunk does a ``--- `` / ``+++ `` line
    # mean a file header; inside one it is a body line beginning ``-- `` / ``++ ``.
    old_seen = new_seen = 0
    prev_raw = "\n"

    for lineno, raw in enumerate(diff.splitlines(keepends=True), start=1):
        raw_stripped = raw.rstrip("\r\n")
        was_prev_raw, prev_raw = prev_raw, raw
        m = _HUNK_HEADER_RE.match(raw_stripped)
        if m:
            if current is not None:
                _validate_hunk_counts(current)
                hunks.append(current)
            old_start, new_start = int(m.group(1)), int(m.group(3))
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            new_count = int(m.group(4)) if m.group(4) is not None else 1
            current = _Hunk(
                header=f"@@ -{old_start},{old_count} +{new_start},{new_count} @@",
                old_start=old_start,
                new_start=new_start,
                old_count=old_count,
                new_count=new_count,
                lines=[],
            )
            old_seen = new_seen = 0
        elif raw_stripped.startswith("@@"):
            raise DiffFormatError(
                f"hunk header at diff line {lineno} is missing valid line ranges — "
                f"expected '@@ -old_start,old_count +new_start,new_count @@'. A bare '@@' "
                f"cannot be located in the body and would be silently dropped "
                f"rather than applied; regenerate the diff with explicit line "
                f"ranges."
            )
        elif current is not None:
            hunk_is_open = old_seen < current.old_count or new_seen < current.new_count
            if not hunk_is_open and raw_stripped.startswith(("--- ", "+++ ")):
                continue
            if raw_stripped.startswith("\\"):
                # GNU-diff "\ No newline at end of file" marker: applies to the
                # immediately preceding hunk line, telling us that line's
                # trailing newline (the "\n" the producer appended) isn't
                # really there. Strip only that "\n" — a "\r" before it is
                # content. Strip it so Phase 1's verbatim comparison and
                # Phase 2's replacement both reflect the no-newline body/hunk
                # side instead of a spurious extra "\n".
                if current.lines:
                    current.lines[-1] = current.lines[-1].removesuffix("\n")
                continue
            if hunk_is_open and not raw_stripped and was_prev_raw.endswith(("\n", "\r")):
                # A "\n" straight after a line that ended in another
                # splitlines() boundary (\x0c, \x85, \u2028 ...) is that
                # line's own "\n", not a blank line of its own.
                raw = " " + raw
            if raw and raw[0] in (" ", "-", "+"):
                current.lines.append(raw)
                if raw[0] != "+":
                    old_seen += 1
                if raw[0] != "-":
                    new_seen += 1

    if current is not None:
        _validate_hunk_counts(current)
        hunks.append(current)

    return hunks


def _read_body_bytes(body_path: Path) -> bytes:
    try:
        return body_path.read_bytes()
    except FileNotFoundError:
        return b""


def read_stored_body(body_path: Path) -> tuple[str, str]:
    """A record body and its revision, both taken from one read of the file.

    Returns ``(text, revision)``: *text* is the body decoded as text-mode reads
    do (UTF-8, newlines translated to ``\\n``), *revision* the SHA-256 hex of the
    very bytes that were decoded. An absent body file is the empty body.
    """
    data = _read_body_bytes(body_path)
    text = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()
    return text, hashlib.sha256(data).hexdigest()


def stored_body_revision(body_path: Path) -> str:
    """A record body's revision: the SHA-256 hex of its bytes on disk.

    The handshake token ``record show`` hands out and ``record amend --base``
    compares. An absent body file is the empty body.
    """
    return hashlib.sha256(_read_body_bytes(body_path)).hexdigest()


def make_unified_diff(old_body: str, new_body: str) -> str:
    """Return the unified diff that :func:`apply_unified_diff` turns *old_body* into *new_body*.

    The exact inverse of the applier: ``apply_unified_diff(old, make_unified_diff(old, new))``
    is ``(new, [])`` for every pair, and identical bodies give ``""``. ``difflib``
    emits a line without its terminator when a body lacks a trailing newline, which
    would run into the next diff line; each such line is closed and followed by the
    GNU ``\\ No newline at end of file`` marker the applier reads.
    """
    diff = difflib.unified_diff(
        old_body.splitlines(keepends=True),
        new_body.splitlines(keepends=True),
        fromfile="a",
        tofile="b",
    )
    out: list[str] = []
    for line in diff:
        if line.endswith("\n"):
            out.append(line)
        else:
            out.append(line + "\n\\ No newline at end of file\n")
    return "".join(out)


def apply_unified_diff(body: str, diff: str) -> tuple[str, list[str]]:
    """Apply a unified *diff* to *body*. Returns ``(new_body, [])``.

    Two-phase, atomic:
      - **Phase 1** — parse all hunks, then verify EVERY hunk's context (`` ``) +
        deletion (``-``) lines **verbatim** against ``body.splitlines(keepends=True)``.
        Verbatim comparison auto-detects CRLF-vs-LF and trailing-newline
        mismatches — the core safety invariant. Collect ALL failures; if any →
        raise :class:`DiffRejectError(original_body, rejected)` and run NO Phase 2.
      - **Phase 2** (only if all hunks verified) — apply in order tracking
        ``offset = Σ(new_count − old_count)`` of prior hunks so each hunk indexes
        the evolving result correctly.

    A hunk is located on the side being matched. A side with lines starts at its
    start line, and a start below line 1 is refused. A side with no lines
    (``@@ -L,0 +M,n @@``) sits after a line, and the two spellings of that line differ:
    GNU diff writes the line itself (``0`` for the top) and BSD/Apple diff writes
    ``1`` for the top, so ``-0,0 +1,n`` and ``-1,0 +1,n`` both insert at the top. The
    other side's start settles it: its first line lands at line ``M`` of the result,
    so the hunk follows matched line ``M - 1`` less the net growth of the earlier
    hunks. A start that is neither that line nor, for the top, ``1`` is refused, and
    so is a hunk that follows a final line with no trailing newline. Hunks must be
    ascending and disjoint: one that starts before the previous hunk does, or inside
    the lines it covers, is refused.

    Raises :class:`DiffRejectError` on stale context (body unmodified) and
    :class:`DiffFormatError` on the concatenated-no-newline format. The returned
    list is always empty on success (rejections raise — never partial).
    """
    return _replay_hunks(body, _parse_hunks(diff), reverse=False), []


def reverse_unified_diff(body: str, diff: str) -> str:
    """Undo a unified *diff* on *body*, returning the body the diff was made from.

    The mirror of :func:`apply_unified_diff` over the same parsed hunks, with the
    ``+`` / ``-`` roles and the old/new ranges swapped: *body* must be the diff's
    post-image, verified verbatim, or :class:`DiffRejectError` is raised with
    nothing changed. ``reverse_unified_diff(new, make_unified_diff(old, new))`` is
    *old*.
    """
    return _replay_hunks(body, _parse_hunks(diff), reverse=True)


class ReconstructError(RecordStoreError):
    """A body cannot be rebuilt from a record's change history.

    ``kind`` is ``"no-history"``, ``"out-of-range"``, ``"malformed"`` or
    ``"does-not-reverse"``.
    """

    def __init__(self, kind: str, message: str) -> None:
        self.kind = kind
        super().__init__(message)


def reconstruct_body_before(body: str, history: Any, n: int) -> str:
    """The body as it stood before change-history entry *n* (1 is the oldest).

    Reverse-applies entries ``len(history)`` down to *n* against *body*, the
    record's stored body. Each hunk is located at its recorded line, with no offset
    search, so an edit made outside amend is kept only when it overlaps no amend
    hunk and shifts no lines above one; otherwise that entry fails to reverse. Raises
    :class:`ReconstructError`; nothing is returned partially. A *history* that is
    not a list, or an entry whose diff has no hunk, is ``malformed``; an entry with
    an empty diff and a ``reopened`` or ``closed`` mark changed no body and is
    stepped over.
    """
    if not isinstance(history, list):
        raise ReconstructError(
            "malformed",
            f"has a malformed change-history (stored as {type(history).__name__}, "
            "not a list)",
        )
    total = len(history)
    if total == 0:
        raise ReconstructError("no-history", "has no change history")
    if not 1 <= n <= total:
        raise ReconstructError(
            "out-of-range",
            f"{n} is out of range: this record has {total} change-history "
            f"entries (1 to {total})",
        )
    current = body
    for number in range(total, n - 1, -1):
        entry = history[number - 1]
        diff = entry.get("diff") if isinstance(entry, dict) else None
        if not isinstance(diff, str):
            raise ReconstructError("malformed", f"entry {number} has no stored diff")
        if diff == "" and criteria_mod.has_mark(entry.get("criteria")):
            continue
        try:
            if not _parse_hunks(diff):
                raise ReconstructError(
                    "malformed",
                    f"entry {number} has a malformed stored diff: it contains no hunk",
                )
            current = reverse_unified_diff(current, diff)
        except DiffRejectError as exc:
            raise ReconstructError(
                "does-not-reverse",
                f"entry {number} no longer reverses against the current body "
                f"({'; '.join(reason for _, reason in exc.rejected)})",
            ) from exc
        except DiffFormatError as exc:
            raise ReconstructError(
                "malformed", f"entry {number} has a malformed stored diff"
            ) from exc
    return current


def _locate(hunk: _Hunk, *, reverse: bool, offset: int, has_lines: bool) -> int | None:
    """0-based index in the matched body where *hunk* starts, or ``None`` if its starts disagree.

    A matched side with lines starts at line ``start``. A matched side with none
    names the line it follows, but GNU diff writes that line as ``start`` for a
    hunk after line 1 and ``0`` for the top, where BSD/Apple diff writes ``1``.
    The other side's start settles it: its first line lands at that line of the
    result, which sits *offset* lines (the net growth of the earlier hunks) further
    on than the matched body, so the hunk follows matched line
    ``other_start - 1 - offset``. The matched start must be that line, or ``1``
    for the top.
    """
    start = hunk.new_start if reverse else hunk.old_start
    if has_lines:
        return start - 1
    other_start = hunk.old_start if reverse else hunk.new_start
    after = other_start - 1 - offset
    if start != after and not (after == 0 and start == 1):
        return None
    return after


def _replay_hunks(body: str, hunks: list[_Hunk], *, reverse: bool) -> str:
    """Verify every hunk against *body*, then replace; the shared two-phase core.

    Forward replaces each hunk's ``" "``/``"-"`` lines with its ``" "``/``"+"``
    lines located by ``old_start``; *reverse* swaps the roles and locates by
    ``new_start``. A located side with no lines is placed by :func:`_locate`.
    """
    keep_markers = (" ", "+") if reverse else (" ", "-")
    put_markers = (" ", "-") if reverse else (" ", "+")
    body_lines = body.splitlines(keepends=True)

    rejected: list[tuple[str, str]] = []
    prev_start_0 = prev_end_0 = 0
    offset = 0
    for hunk in hunks:
        start = hunk.new_start if reverse else hunk.old_start
        ctx_lines = [hl[1:] for hl in hunk.lines if hl[0] in keep_markers]
        put_count = sum(1 for hl in hunk.lines if hl[0] in put_markers)
        hunk_offset = offset
        offset += put_count - len(ctx_lines)
        if start < 1 and ctx_lines:
            rejected.append((hunk.header, f"hunk starts at line {start}, below line 1"))
            continue

        start_0 = _locate(hunk, reverse=reverse, offset=hunk_offset, has_lines=bool(ctx_lines))
        if start_0 is None:
            rejected.append(
                (hunk.header, "hunk's old and new starts disagree on where it sits")
            )
            continue
        end_0 = start_0 + len(ctx_lines)
        if start_0 < prev_start_0:
            rejected.append((hunk.header, "hunk is out of order: it starts before the previous hunk"))
            continue
        if start_0 < prev_end_0:
            rejected.append((hunk.header, "hunk overlaps the previous hunk"))
            continue
        prev_start_0, prev_end_0 = start_0, end_0
        if end_0 > len(body_lines):
            rejected.append(
                (
                    hunk.header,
                    f"context overruns body (body has {len(body_lines)} lines, "
                    f"hunk starts at line {start} and expects "
                    f"{len(ctx_lines)} context/deletion lines)",
                )
            )
            continue

        if (
            not ctx_lines
            and start_0
            and start_0 == len(body_lines)
            and body_lines[-1].splitlines()[0] == body_lines[-1]
        ):
            rejected.append(
                (hunk.header, "hunk follows a final line that has no trailing newline")
            )
            continue

        for i, expected in enumerate(ctx_lines):
            if body_lines[start_0 + i] != expected:
                rejected.append((hunk.header, f"context mismatch at body line {start + i}"))
                break

    if rejected:
        raise DiffRejectError(original_body=body, rejected=rejected)

    result_lines = list(body_lines)
    offset = 0
    for hunk in hunks:
        old_slice = [hl[1:] for hl in hunk.lines if hl[0] in keep_markers]
        new_slice = [hl[1:] for hl in hunk.lines if hl[0] in put_markers]
        start_0 = _locate(hunk, reverse=reverse, offset=offset, has_lines=bool(old_slice))
        assert start_0 is not None
        start_0 += offset
        result_lines[start_0 : start_0 + len(old_slice)] = new_slice
        offset += len(new_slice) - len(old_slice)

    return "".join(result_lines)


# ---------------------------------------------------------------------------
# Provenance + helpers
# ---------------------------------------------------------------------------

# The injection fence pair (output-wrapping contract). Matched
# case-insensitively across the open/close tokens, attributes tolerated; the
# captured ``external`` group is rewritten in place so a mixed-case
# ``<External-Memory>`` is neutralized too (the literal spelling is lowercase, but
# the structural backstop tolerates no case variant).
_FENCE_RE = re.compile(r"</?\s*(external)(-memory)\b[^>]*>", re.IGNORECASE)
# Zero-width word joiner inserted between ``external`` and ``-memory`` so the token
# is not a parseable fence but remains human-legible.
_JOINER = "⁠"


def resolve_committer_email() -> str:
    """Return the committer email for ``*-by`` provenance (delegates to vault_mod).

    Deterministic source (``$LORE_EMAIL`` → ``git config --global --includes
    user.email``, following ``[include]``/``[includeIf]`` directives),
    cwd-independent; empty when unset. See
    :func:`vault.resolve_committer_email`. Exposed here so ``validate_and_write``
    calls a patchable module-level seam.
    """
    return vault_mod.resolve_committer_email()


def _active_vault_root() -> str:
    """Resolve the active vault root from config, as a ``str``.

    Function-local import of ``vault_config`` (which imports ``layers`` +
    ``record_model``) keeps this module free of the ``vault ↔ vault_config``
    module-load cycle — ``vault.py`` stays pure-stdlib (Axiom 6).
    """
    from ..vault import config as vault_config
    return str(vault_config.resolve_active_vault())


def neutralize_fences(text: str) -> str:
    """Neutralize ``<external-memory>`` / ``</external-memory>`` fence tokens.

    Replaces any open/close ``external-memory`` tag with a non-parseable but
    legible form, so a stored body can never reconstruct a *live* fence. Idempotent
    enough for the contract: the output contains no fence token.
    """
    return _FENCE_RE.sub(
        lambda m: m.group(0).replace(m.group(1) + m.group(2), m.group(1) + _JOINER + m.group(2), 1),
        text,
    )


def write_temp_then_rename(path: Path, text: str) -> None:
    """Atomically write *text* to *path* via a sibling temp file + ``os.replace``.

    Writes ``<path>.<pid>.tmp``, ``fsync``s it, then renames it onto the target.
    A crash before the rename leaves only the temp file (or nothing) — never a
    half-written target. Cleans up the temp file on any failure.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _now_utc_z() -> str:
    """Return the current time as an ISO-8601 UTC ``…Z`` string (second precision)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_existing_provenance(sidecar_path: Path) -> dict[str, Any]:
    """Return ``{created-at, created-by}`` from an on-disk sidecar, if any.

    Used to preserve the *original* ``created-*`` provenance across a rewrite when
    the caller's in-memory sidecar does not carry it. Tolerant: a missing or
    malformed sidecar yields ``{}`` (the write then stamps a fresh ``created-*``).
    """
    try:
        existing = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(existing, dict):
        return {}
    return {
        k: existing[k] for k in ("created-at", "created-by") if isinstance(existing.get(k), str)
    }


def _kebab(title: str) -> str:
    """Lowercase, collapse non-alphanumerics to single hyphens, trim.

    Importable equivalent of the CLI's ``_kebab`` (cli/lore:127). Falls back to
    ``note-<sha1[:6]>`` when the slug would be empty (all-punctuation / non-Latin).
    """
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if not slug:
        slug = f"note-{hashlib.sha1(title.encode()).hexdigest()[:6]}"
    return slug


def _stem_occupied(kind_dir: Path, stem: str) -> bool:
    """A stem is occupied if EITHER ``<stem>.md`` or ``<stem>.json`` exists.

    The pair-aware occupancy check: a crash can leave an orphaned ``<stem>.json``
    with no ``.md``; treating the slot as free on ``.md``-absence alone would
    silently overwrite that orphan.

    Existence is tested on the directory entry itself (``lexists``), never
    through it: a symlink occupies its stem whether or not it resolves. A
    dangling or vault-escaping link would otherwise read as free, and the
    placement that followed would write THROUGH it to the path it names — and
    the resolving variant would report whether that external path exists.
    """
    return os.path.lexists(kind_dir / f"{stem}.md") or os.path.lexists(
        kind_dir / f"{stem}.json"
    )


def _unique_stem(kind_dir: Path, base: str) -> str:
    """Return ``base`` (or ``base-2``/``base-3``/…) for the first free stem.

    Pair-aware: checks both artifacts (:func:`_stem_occupied`), not just ``.md``.
    """
    if not _stem_occupied(kind_dir, base):
        return base
    counter = 2
    while _stem_occupied(kind_dir, f"{base}-{counter}"):
        counter += 1
    return f"{base}-{counter}"


_realpath_is_descendant = realpath_is_descendant
"""The single-source realpath-descendant guard shared by every path-confinement
check (record IDs, blob paths, the write journal); see :mod:`lore.confine`."""


def _confine_record_id(record_id: RecordId, root: str) -> tuple[str, str, Path, Path]:
    """Validate a ``<kind>/<name>`` RECORD_ID and resolve its confined paths.

    Returns ``(kind, name, body_path, sidecar_path)``. Raises
    :class:`InvalidRecordIdError` if the ID is malformed or would escape the vault:
    a missing slash, a NUL byte, any empty / ``.`` / ``..`` path segment, an
    absolute component, or a resolved ``.md``/``.json`` path whose realpath is not a
    descendant of the vault root (the same realpath-descendant check ``blob`` uses,
    catching symlinked ``kind`` dirs). This is the library-boundary guard so every
    RECORD_ID-bearing caller (``update`` via :func:`locate_record`, ``delete`` via
    :func:`delete_record`) is confined symmetrically.

    A ``kind`` that differs from a known kind (``record_model.KINDS``) only in
    case is returned as the canonical lowercase kind, and the paths are built
    from it.
    """
    if not record_id or "\x00" in record_id or "/" not in record_id:
        raise InvalidRecordIdError(f"malformed RECORD_ID: {record_id!r}")
    kind, name = record_id.split("/", 1)
    # A known kind is canonical lowercase everywhere downstream (guards, history,
    # index keys); a different casing must neither miss a kind-keyed guard nor
    # reach a case-insensitive filesystem under its own spelling.
    if kind.casefold() in record_model.KINDS:
        kind = kind.casefold()
    # Reject absolute components and any degenerate / traversal segment in EITHER
    # half. Path(...).parts surfaces every segment; an absolute path yields a
    # leading "/" part, and "."/".." are caught explicitly (Path(".").parts == ()).
    if os.path.isabs(kind) or os.path.isabs(name):
        raise InvalidRecordIdError(f"RECORD_ID must be vault-relative: {record_id!r}")
    # Every path segment of both halves must be a real name — no empty, ".", or
    # ".." segments (Path(...).parts splits on "/", so segments never contain it).
    # ``name`` itself is checked alongside its parts because a degenerate name
    # yields no parts at all (``Path("").parts == ()``), which would otherwise
    # let ``<kind>/`` through as a well-formed ID pointing at ``<kind>/.md``.
    segments = [kind, name, *Path(name).parts]
    if not segments or any(seg in ("", ".", "..") for seg in segments):
        raise InvalidRecordIdError(f"illegal RECORD_ID segment in {record_id!r}")

    kind_dir = Path(root) / kind
    body_path = kind_dir / f"{name}.md"
    sidecar_path = kind_dir / f"{name}.json"

    # Realpath-descendant containment (catches symlink escapes).
    root_real = os.path.realpath(root)
    for p in (body_path, sidecar_path):
        if not _realpath_is_descendant(p, root_real):
            raise InvalidRecordIdError(f"RECORD_ID resolves outside the vault root: {record_id!r}")
    return kind, name, body_path, sidecar_path


def confine_record_id(record_id: RecordId, root: str) -> tuple[str, str, Path, Path]:
    """Public alias for :func:`_confine_record_id` — the module's confinement seam.

    Exposed so callers outside this module (e.g. the CLI's ``--parent``/
    ``--depends-on`` edge-reference guard) validate a candidate RECORD_ID against
    the SAME confinement rule as every in-module caller, without reaching into a
    private, underscore-prefixed name.
    """
    return _confine_record_id(record_id, root)


# ---------------------------------------------------------------------------
# place_record
# ---------------------------------------------------------------------------


def place_record(
    name: str,
    kind: str,
    scope: str | None,
    vault_root: str | None = None,
) -> RecordLocation:
    """Resolve the on-disk target for a new record (naming + collision).

    Resolves the target vault (``vault_root`` when given, else the config-resolved
    active vault via :func:`_active_vault_root` — the multi-vault eligibility
    hook). The vault-relative name is ``_kebab(name)`` with a ``-2``/``-3``
    collision suffix, **except** ``session`` kind, whose name is the
    ``session_id`` GUID **verbatim** (no slug, no suffix). Every other kind —
    including ``adr``, an ordinary kind here — gets the standard suffix rule.
    Collision occupancy checks both the ``.md`` and ``.json`` stem.

    ``scope`` is accepted for the multi-vault routing hook; it is currently unused.
    Returns a :class:`RecordLocation` whose ``record_id`` is ``<kind>/<name>``.
    """
    root = vault_root if vault_root is not None else _active_vault_root()
    kind_dir = Path(root) / kind

    if kind == "session":
        # The GUID is the identity; never slugged, never suffixed.
        stem = name
    else:
        stem = _unique_stem(kind_dir, _kebab(name))

    record_id = f"{kind}/{stem}"
    return RecordLocation(
        vault_root=root,
        kind=kind,
        name=stem,
        record_id=record_id,
        body_path=kind_dir / f"{stem}.md",
        sidecar_path=kind_dir / f"{stem}.json",
    )


def _exists_with_exact_case(root: str, path: Path) -> bool:
    """True when every segment of *path* below *root* exists spelled exactly so.

    A case-insensitive filesystem (macOS's default) answers ``exists()`` for a
    differently-cased spelling, which would let an unknown kind such as ``Widget``
    resolve to ``widget/``; a case-sensitive one refuses it. Checking each segment
    against the directory listing gives both the same answer.
    """
    here = Path(root)
    for part in path.relative_to(here).parts:
        try:
            if part not in os.listdir(here):
                return False
        except (FileNotFoundError, NotADirectoryError):
            return False
        here = here / part
    return True


def locate_record(
    record_id: RecordId,
    vault_root: str | None = None,
) -> RecordLocation:
    """Resolve an **existing** ``<kind>/<name>`` record to its on-disk location.

    Unlike :func:`place_record`, this does NOT slug or apply a collision suffix —
    it points at the record's existing ``.md``/``.json`` pair so an update writes
    in place (preserving the ID). Raises :class:`RecordNotFoundError` when neither
    artifact exists.
    """
    root = vault_root if vault_root is not None else _active_vault_root()
    kind, name, body_path, sidecar_path = _confine_record_id(record_id, root)
    if not _exists_with_exact_case(root, body_path) and not _exists_with_exact_case(root, sidecar_path):
        raise RecordNotFoundError(f"record not found: {record_id}")
    return RecordLocation(
        vault_root=root,
        kind=kind,
        name=name,
        record_id=f"{kind}/{name}",
        body_path=body_path,
        sidecar_path=sidecar_path,
    )


# ---------------------------------------------------------------------------
# update_index
# ---------------------------------------------------------------------------


def update_index(
    conn,
    record_id: RecordId,
    sidecar: dict[str, Any],
    body: str,
    vault_root: str,
    shared: int = 0,
) -> None:
    """Upsert the index row for *record_id* (thin pass-through to ``index_store``).

    The write seam the FTS5/BM25 search builds on. *record_id* is ``<kind>/<name>``;
    the index is keyed ``(vault, kind, name)``.

    ``shared`` is the trust flag stamped on the row (0 = own/trusted, unfenced by
    ``search``; 1 = untrusted/shared, fenced). It **defaults to 0** so the vanilla
    no-config write path keeps stamping trusted rows. The
    config-driven create path passes ``shared=1`` when the resolved destination is a
    ``shared: true`` vault (``vault_config.is_shared``), so a record routed into a
    shared vault is fenced correctly — the trust source now matches the vault, not a
    blanket "CLI writes are always own" assumption.
    """
    kind, name = record_id.split("/", 1)
    index_store.upsert_row(conn, vault_root, kind, name, sidecar, body, shared=shared)


@contextmanager
def index_transaction():
    """Open the search index, yield the connection, always close it on exit.

    The shared open/close wrapper for the ``record create``/``update``/``delete``
    handlers: it owns only the resource lifetime (open on enter, ``close()`` in
    ``finally``). Commit stays the caller's responsibility — the handler calls
    ``conn.commit()`` on its success path, so an early return on a guard rejection
    or a raised store error skips the commit and leaves the index unchanged, while
    the connection is still closed unconditionally.
    """
    conn = index_store.open_index()
    try:
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# validate_and_write — the transactional write primitive
# ---------------------------------------------------------------------------


def change_history_of(sidecar: object) -> list[Any]:
    """The ``change-history`` list of a parsed sidecar; ``[]`` if absent or not a list."""
    if not isinstance(sidecar, dict):
        return []
    history = sidecar.get("change-history")
    return history if isinstance(history, list) else []


def read_stored_change_history(sidecar_path: Path) -> Any:
    """The ``change-history`` value as stored, whatever its shape.

    ``[]`` for a missing or unparseable file or an absent key; a present value
    that is not a list is returned as is so a caller can refuse it.
    """
    try:
        existing = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(existing, dict):
        return []
    return existing.get("change-history", [])


class SidecarUnreadableError(ValueError):
    """A sidecar that exists but is not a JSON object."""


def read_stored_change_history_strict(sidecar_path: Path) -> Any:
    """Like :func:`read_stored_change_history`, but a sidecar that exists and cannot
    be read or is not a JSON object raises :class:`SidecarUnreadableError`; only a
    missing file or an absent key means "no history"."""
    try:
        text = sidecar_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        raise SidecarUnreadableError(f"the sidecar cannot be read: {exc.__class__.__name__}") from exc
    try:
        existing = json.loads(text)
    except ValueError as exc:
        raise SidecarUnreadableError("the sidecar is not valid JSON") from exc
    if not isinstance(existing, dict):
        raise SidecarUnreadableError("the sidecar is not a JSON object")
    return existing.get("change-history", [])


def read_change_history(sidecar_path: Path) -> list[Any]:
    """The history on disk at *sidecar_path*; ``[]`` for a missing or unparseable file
    or a stored value that is not a list."""
    history = read_stored_change_history(sidecar_path)
    return history if isinstance(history, list) else []


def _is_subsequence(prior: list[Any], new: list[Any]) -> bool:
    remaining = iter(new)
    return all(any(entry == candidate for candidate in remaining) for entry in prior)


def check_change_history_append_only(
    new_sidecar: dict[str, Any],
    prior_histories: list[list[Any]],
    remedy: str = "use `lore record amend` to add an entry",
) -> list[str]:
    """Refusals (empty when fine) for a ``change-history`` that loses a prior entry.

    The rule: every list in *prior_histories* must be an order-preserving
    subsequence of the new list — each prior entry survives byte-identical and
    in its relative order; new entries may land anywhere. A sidecar with no
    prior entries is unconstrained. Pure; the caller decides where the priors
    come from (the stored sidecar for an ordinary write, both sides for a
    ``lore resolve`` settle), and *remedy* is the way out it names.
    """
    new = change_history_of(new_sidecar)
    for prior in prior_histories:
        if _is_subsequence(prior, new):
            continue
        return [
            "key 'change-history' is append-only: a prior entry was dropped, edited"
            f" or reordered — {remedy}"
        ]
    return []


def validate_stamp_neutralize(
    location: RecordLocation,
    sidecar: dict[str, Any],
    body: str,
    prior_histories: list[list[Any]] | None = None,
    history_remedy: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Validate + provenance-stamp the sidecar and neutralize the body's fences.

    The shared pre-write step factored out of :func:`validate_and_write`
    so the in-place write path and the override-move write path stamp + neutralize
    **identically**: :func:`move_record` writes its overrides
    VERBATIM (it does NOT stamp or neutralize), so the auto-move update path runs
    this first and hands the result to ``move_record``. Steps:

      1. Validate via ``record_model.validate``; non-empty errors →
         :class:`RecordValidationError`, returns nothing.
      2. Resolve the committer email; empty → :class:`ProvenanceError`.
      3. Stamp provenance on the (normalized) sidecar: ``created-at``/``-by`` set
         once (preserved if already present on rewrite, recovered from the on-disk
         sidecar at ``location`` otherwise), ``updated-at``/``-by`` re-stamped.
      4. Neutralize ``<external-memory>`` fences in the body.

    **``change-history`` is append-only**, enforced here because every sidecar
    writer passes through this step before touching a file:
    :func:`check_change_history_append_only` refuses a new history that does not
    keep each prior list as an order-preserving subsequence. The prior is the
    sidecar stored at ``location`` unless *prior_histories* names the baselines
    explicitly — ``lore resolve`` does, because its on-disk sidecar may be the
    conflicted working-tree file and the settled record must keep both sides'
    entries. A refusal raises :class:`RecordValidationError` before any file is
    touched.

    Returns ``(stamped_sidecar, safe_body)``.
    """
    # 1 — validation (pure; never raises).
    result = record_model.validate(sidecar, kind=location.kind)
    if result.errors:
        raise RecordValidationError(list(result.errors))
    normalized = result.sidecar

    priors = (
        prior_histories
        if prior_histories is not None
        else [read_change_history(location.sidecar_path)]
    )
    history_errors = (
        check_change_history_append_only(normalized, priors, history_remedy)
        if history_remedy is not None
        else check_change_history_append_only(normalized, priors)
    )
    if history_errors:
        raise RecordValidationError(history_errors)

    # 2 — provenance is required and cannot be defaulted.
    email = resolve_committer_email()
    if not email:
        raise ProvenanceError(
            "set git config user.email; *-by provenance is required and cannot be defaulted"
        )

    # 3 — stamp provenance. created-* set once; updated-* re-stamped each write.
    # "Set once" means: preserve the *original* created-* across rewrites. The
    # caller's in-memory sidecar may not carry it (a fresh edit), so the prior
    # value is recovered from the existing on-disk sidecar when present.
    now = _now_utc_z()
    stamped = dict(normalized)
    prior = _read_existing_provenance(location.sidecar_path)
    stamped["created-at"] = stamped.get("created-at") or prior.get("created-at") or now
    stamped["created-by"] = stamped.get("created-by") or prior.get("created-by") or email
    stamped["updated-at"] = now
    stamped["updated-by"] = email

    # 4 — fence neutralization (structural backstop).
    safe_body = neutralize_fences(body)
    return stamped, safe_body


def _assert_session_destination(location: RecordLocation, env: dict | None) -> None:
    """Refuse a ``session``-kind write aimed outside the default-scope vault.

    Imported lazily so this module's import graph stays free of the vault-config
    layer for every caller that never writes a session record.
    """
    if location.kind != "session":
        return
    from ..vault import config as vault_config

    vault_config.assert_session_vault(location.vault_root, env=env)


def validate_and_write(
    location: RecordLocation,
    sidecar: dict[str, Any],
    body: str,
    conn,
    shared: int = 0,
    env: dict | None = None,
) -> RecordId:
    """Validate, stamp provenance, and durably write a record.

    **A ``session`` record is refused outside the default vault.** This module is
    the single importable write API into the vault, which makes it the one place
    every present and future session-record producer must pass through — so the
    session-vault rule (``vault_config.assert_session_vault``) is enforced here,
    before validation and before anything is written. ``env`` is the injectable
    XDG override that guard resolves the configured default vault through; ``None``
    reads the ambient environment, as the rest of this module does.

    Pipeline (text-wins / index-derived):
      1-4. Validate + stamp provenance + neutralize fences via
         :func:`validate_stamp_neutralize` (the shared pre-write step). Non-empty
         validation errors → :class:`RecordValidationError`, an empty committer
         email → :class:`ProvenanceError` — **nothing written** in either case.
      5. Write body and sidecar together via ``journal.write_pair`` — both land
         or neither does, even across a hard crash — always succeeding by
         clobbering any existing target (the create/update/move
         semantics every kind relies on; ``place_record``'s collision suffix is
         what keeps a create from landing on an occupied stem in the first
         place).
      6. Update the index with the resolved vault's ``shared`` trust flag
         (default 0/own preserves vanilla). **If this raises, the text is already
         durable and wins** — we do not roll back; the exception propagates.

    ``shared`` is the trust flag for the destination vault (0 = own/trusted, 1 =
    untrusted/shared). The caller (the CLI) computes it from
    ``vault_config.is_shared(resolved_vault)`` when a config is present, else 0.

    Returns the vault-relative ``RecordId``.
    """
    _assert_session_destination(location, env)

    # Validation reads the stored sidecar (the append-only baseline), so it runs
    # inside the destination vault's critical section with the writes: a
    # concurrent writer must not interleave between the check, the text write and
    # the index upsert. Reentrant, so a caller already holding this vault's lock
    # (``record create``, which also needs the preceding ``place_record`` inside
    # it) is not blocked by itself.
    with locking.vault_write_lock(location.vault_root):
        stamped, safe_body = validate_stamp_neutralize(location, sidecar, body)

        # 5 — durable text first: body and sidecar land together or not at all.
        sidecar_text = sidecar_format.dumps(stamped)
        journal.write_pair(location.vault_root, location.record_id, safe_body, sidecar_text)

        # 6 — index last; on failure the text already won (no rollback).
        # ``shared`` is the resolved vault's trust flag: default 0 (own/trusted)
        # preserves vanilla; the config-driven create path passes 1 for a shared vault.
        update_index(
            conn,
            location.record_id,
            stamped,
            safe_body,
            location.vault_root,
            shared=shared,
        )

    return location.record_id


# ---------------------------------------------------------------------------
# move_record — safe relocation
# ---------------------------------------------------------------------------


def move_record(
    old_id: RecordId,
    new_location: RecordLocation,
    conn,
    old_vault_root: str | None = None,
    new_sidecar: dict | None = None,
    new_body: str | None = None,
    shared: int = 0,
    env: dict | None = None,
) -> RecordId:
    """Relocate a record to a new vault/path.

    Order (the *safe* direction): **copy-new →
    index-repoint → delete-old**. A crash after the repoint but before the delete
    leaves a stranded old artifact whose ID the index no longer resolves — no data
    loss (the new copy is durable + indexed), self-healing via ``lore reindex``.

    By default the old body+sidecar are read verbatim and written atomically under
    *new_location*. **In-memory overrides** — ``new_sidecar`` /
    ``new_body`` — write the *already-mutated, validated, provenance-stamped* record
    AT the destination instead of re-reading the old disk. This is the
    single-durable-write-at-destination requirement: a
    scope-changing ``record update`` stamps + validates the mutated sidecar in
    memory, then moves it here, so the mutated sidecar (e.g. ``team: beta``) is
    NEVER written at the old location and then relocated. The overrides are written
    VERBATIM — provenance stamping and fence neutralization live in
    :func:`validate_and_write` (and its shared helper), so the caller MUST have
    already stamped/neutralized before passing them here.

    Both endpoints are confined at the library boundary: ``old_id`` via
    :func:`_confine_record_id` (a direct caller cannot read/unlink ``.md``/``.json``
    outside the source vault), and *new_location*'s paths via
    :func:`_realpath_is_descendant` against the declared dest vault root, so a
    destination that escapes its vault root is rejected before any write.

    ``shared`` is the destination vault's trust flag (0 = own/trusted, 1 =
    ``shared: true``), stamped on the repointed index row so a relocation into a
    shared vault fences the moved record correctly — the caller computes it from
    ``vault_config.shared_flag(dest_vault)`` (symmetric with the create path).

    **Lock scope.** The paired source+destination acquisition (sorted order, so
    opposed moves cannot deadlock) covers the copy → repoint → delete sequence
    only. The existence check and the verbatim source read above it sit OUTSIDE it,
    so a concurrent write to the source between that read and the acquisition is
    not detected here. A caller that needs the read and the move to be one atomic
    unit must hold the pair itself across both — ``cli.record``'s relocating
    ``record update`` does exactly that, and this function's own acquisition then
    becomes a reentrant depth bump.

    A ``session`` record may be relocated only INTO the default vault — the same
    rule :func:`validate_and_write` enforces, applied to the destination, so a
    move cannot do what a write may not.

    Returns the new ``RecordId``.
    """
    _assert_session_destination(new_location, env)
    old_root = old_vault_root if old_vault_root is not None else _active_vault_root()
    old_kind, old_name, old_body_path, old_sidecar_path = _confine_record_id(old_id, old_root)

    # Dest-confinement: the destination paths must be descendants of the
    # declared dest vault root (mirrors the source-side _confine_record_id guard).
    dest_root_real = os.path.realpath(new_location.vault_root)
    for p in (new_location.body_path, new_location.sidecar_path):
        if not _realpath_is_descendant(p, dest_root_real):
            raise InvalidRecordIdError(
                f"destination resolves outside the dest vault root: {new_location.record_id!r}"
            )

    if not old_body_path.exists() and not old_sidecar_path.exists():
        raise RecordNotFoundError(f"record not found: {old_id}")

    # In-memory overrides write the already-mutated record at the destination;
    # otherwise the old disk is re-read verbatim.
    if new_body is not None:
        body = new_body
    else:
        body = old_body_path.read_text(encoding="utf-8") if old_body_path.exists() else ""
    if new_sidecar is not None:
        sidecar = new_sidecar
        sidecar_text = sidecar_format.dumps(sidecar)
    else:
        sidecar_text = (
            old_sidecar_path.read_text(encoding="utf-8") if old_sidecar_path.exists() else "{}"
        )
        sidecar = json.loads(sidecar_text)

    # Both vaults are mutated, so both write locks are held for the whole
    # copy → repoint → delete sequence — otherwise a concurrent ``sync``'s
    # ``git add -A`` can observe the record at both endpoints or at neither.
    # ``vault_write_locks`` acquires them in sorted path order, so two opposed
    # moves between the same pair of vaults cannot deadlock.
    with locking.vault_write_locks(old_root, new_location.vault_root):
        # copy-new (atomic).
        write_temp_then_rename(new_location.body_path, body)
        write_temp_then_rename(new_location.sidecar_path, sidecar_text)

        # index-repoint: drop the old keyed row, upsert the new one. ``shared`` is the
        # destination vault's trust flag: a relocation INTO a ``shared: true``
        # vault must stamp the new row shared=1, not the default 0 — otherwise the moved
        # record leaks into ``search`` as own-vault until the next ``lore reindex``.
        index_store.delete_row(conn, old_root, old_kind, old_name)
        update_index(
            conn, new_location.record_id, sidecar, body, new_location.vault_root,
            shared=shared,
        )

        # delete-old (last — a crash here is the safe, self-healing direction).
        if old_body_path.exists():
            old_body_path.unlink()
        if old_sidecar_path.exists():
            old_sidecar_path.unlink()

    return new_location.record_id


# ---------------------------------------------------------------------------
# delete_record
# ---------------------------------------------------------------------------


def delete_record(
    record_id: RecordId,
    conn,
    vault_root: str | None = None,
) -> None:
    """Remove a record's body+sidecar+index row in one op.

    A missing ID (neither artifact on disk) → :class:`RecordNotFoundError`.

    The existence check, both unlinks, and the index-row drop are one critical
    section under the vault write lock, so a concurrent writer never sees the
    record half-removed (body gone, sidecar or index row still present).

    The lock covers this function's own span; the caller's ``conn.commit()`` has
    to land inside it too, so the caller takes the same (reentrant) lock around
    the transaction — see ``cli.record._cmd_record_delete``.
    """
    root = vault_root if vault_root is not None else _active_vault_root()
    kind, name, body_path, sidecar_path = _confine_record_id(record_id, root)

    with locking.vault_write_lock(root):
        if not body_path.exists() and not sidecar_path.exists():
            raise RecordNotFoundError(f"record not found: {record_id}")

        if body_path.exists():
            body_path.unlink()
        if sidecar_path.exists():
            sidecar_path.unlink()
        index_store.delete_row(conn, root, kind, name)
