#!/usr/bin/env python3
"""Check-run save — writes one operator answer to one waiting pending check. No CLI.

`save(runner, vault, spec_id, key, shown, answer, notes)` saves `passed`, `failed` or `closed` for
the pending check `key` (`check_run.check_key(row)`: criterion id, bare building slice) of the spec
`spec_id` in `vault`. `shown` is what the operator was shown: `Shown(status, criterion_words, check,
how)`, which `shown_of(row)` builds from a `checklist_gather` row. The answer is refused only when
the check itself changed since it was shown, never because the spec's revision moved: the spec is
read fresh, the check is compared with `shown`, and the write is guarded by the revision that fresh
read returned. When lore reports the spec changed after that read, the spec is read again and
compared again (the criterion words, the check and the how, not the revision), up to `MAX_ATTEMPTS`
reads, so an edit elsewhere in the spec is carried through and an edit to the check is refused.

The result is a `SaveResult(saved, code, line)`: `saved` true with `code` None, or false with `code` a
member of `REASON_CODES`; `line` is one line, `saved: ACn <answer>` or `refused: ACn <code> — <message>`.
`save` returns a refusal rather than raising, so a refusal on one answer never stops the next.

What is written, in one lore write, with a history line `  - <today> <answer>: <words>` appended to
the entry:

* `failed` — `record update --base`. Empty notes are refused (`words-required`).
* `passed` — `record amend --close <criterion> --initiated-by operator --reason <fixed text> --base`;
  empty notes record `passed on the check list (no note)`.
* `closed` — the same amend with its own fixed reason (closed on the operator's word); the line's words
  are `waiting.closed_words(reason)`, the reason being the flattened notes when any.

When the criterion is already closed (`lore record criteria` lists it, or lore refuses the close as
already closed because another session closed it after that read) a `passed` or `closed` answer is
written with `record update` alone: its own history line, no second close. A criterion lore will not
close (no slice covered it) is `close-refused`.

The operator's notes are flattened to one line with control and format characters removed, are
certified by `waiting_gate.certify_answer` (a credential-shaped text is refused there), and travel only
in the stdin body, never in an argv; the close reasons are fixed text. An unclassified check is
answered without a class and is never classified. Lore's own output is never put in the result.

`undo(runner, vault, spec_id, checks)` puts back to waiting the checks one batch saved. `checks` is a
sequence of `(key, answer saved)` or `(key, answer saved, line written)`; each is read fresh and given one
`waiting` line with the fixed words `waiting_gate.PUT_BACK_WORDS`, certified by `waiting_gate.certify_put_back`,
in one guarded `record update` (history stays append-only). A check already waiting counts as put back and gets
no second line, so a re-run after an interruption finishes the rest. A check whose latest line is not the answer
saved (or, when the line this run wrote is given as `SaveResult.written`, `(date, answer, words)`, is not that
line) is left as it is (`answered-since`). With `refuse_closed`, so is a check whose criterion lore reports
closed when its write is about to be made (`criterion-closed`; the closed state is re-read for every check, so a
close after an earlier read, or on a re-run, still refuses it; when lore cannot say it is `spec-unreadable`, to
run again). It returns one `UndoResult(key, put_back, code, rerun, line)` per check and a refusal on one never
stops the next; `rerun` is true for the codes in `RERUN_CODES` (the spec could not be read or written, it kept
changing, lore too old), which a later run could change. No words come from the
operator; it reopens no criterion and writes no ledger line.

`undo_blockers(runner, vault, spec_id, checks)` re-reads lore's closed state and the spec at call time
(nothing is kept between calls) and returns a tuple of `Blocker(criterion, check, cannot_say)`: one per
distinct criterion of `checks` that is closed now, whether or not the batch closed it, with `check` the
words of the check on that criterion whose history holds a `passed` or `closed` line, or None when no
entry holds one. When lore cannot say, or the spec cannot be read, the tuple is one `Blocker` with
`cannot_say` true, never empty. The caller refuses the undo before any write when the tuple is not empty.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import NamedTuple

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_gather  # noqa: E402
import followup_gather as gather  # noqa: E402
import spec_write as sw  # noqa: E402
import waiting  # noqa: E402
import waiting_gate  # noqa: E402
import words_file  # noqa: E402
from checklist_answer import (  # noqa: E402
    _CLOSE_REASON as PASSED_CLOSE_REASON,
    _CLOSE_REFUSED_TEXTS,
    _CRITERION_RE,
    _DEFAULT_PASSED_WORDS,
    _GATE_CODES,
    _append_history,
    _bare,
    _guarded_write,
    _landed,
    _probe,
    _read_spec,
)
from gate_plumbing import Refusal, safe  # noqa: E402

ANSWERS = ("passed", "failed", "closed")
MAX_ATTEMPTS = 3
CLOSED_CLOSE_REASON = "closed on the operator's word on the check list"
_ALREADY_CLOSED_TEXT = "is already closed"

OWN_CODES = (
    "invalid-answer",
    "unsafe-name",
    "shared-vault",
    "lore-too-old",
    "spec-unreadable",
    "malformed-section",
    "entry-not-found",
    "entry-not-waiting",
    "criterion-changed",
    "check-changed",
    "how-changed",
    "words-required",
    "close-refused",
    "write-failed",
    "stale",
)
UNDO_CODES = ("answered-since", "criterion-closed", *waiting_gate.PUT_BACK_REASON_CODES)
RERUN_CODES = ("spec-unreadable", "write-failed", "stale", "lore-too-old")
REASON_CODES = tuple(
    dict.fromkeys(
        (*OWN_CODES, *UNDO_CODES, *waiting_gate.ANSWER_REASON_CODES, *_GATE_CODES, *sorted(waiting.REASON_CODES))
    )
)


class Shown(NamedTuple):
    status: str
    criterion_words: str
    check: str
    how: str


class SaveResult(NamedTuple):
    saved: bool
    code: str | None
    line: str
    written: tuple | None = None


class UndoResult(NamedTuple):
    key: tuple
    put_back: bool
    code: str | None
    rerun: bool
    line: str


class Blocker(NamedTuple):
    criterion: str | None
    check: str | None
    cannot_say: bool = False


class _AlreadyClosed(Exception):
    """Lore refused a close because another session closed the criterion after it was read."""


def shown_of(row) -> Shown:
    """What the operator was shown for the `checklist_gather` row `row`."""
    entry = row.entry
    return Shown(entry.status, row.words or "", entry.check or "", entry.how or "")


def _changed(entry: waiting.WaitingEntry, words: str, shown: Shown) -> str | None:
    """The refusal code for the first of the criterion words, the check and the how that differs from
    what was shown, else None."""
    if words != shown.criterion_words:
        return "criterion-changed"
    if (entry.check or "") != shown.check:
        return "check-changed"
    if (entry.how or "") != shown.how:
        return "how-changed"
    return None


def _check_shapes(vault: str, spec_id: str, key: tuple) -> None:
    criterion, slice_ = key
    if not gather._shape_ok(vault) or "/" in vault or slice_ is None or not _CRITERION_RE.fullmatch(criterion):
        raise Refusal("a value has a shape that cannot be used", "unsafe-name", 2)
    _bare(spec_id, "spec/")
    _bare(f"task/{slice_}", "task/")


def _words_for(answer: str, notes: str) -> str:
    flat = words_file.flatten(notes or "")
    if answer == "closed":
        return waiting.closed_words(flat)
    if flat:
        return flat
    if answer == "failed":
        raise Refusal("a failed answer needs words saying what failed", "words-required", 1)
    return _DEFAULT_PASSED_WORDS


def read_closed(runner, vault: str, spec_id: str) -> frozenset | None:
    """The criteria lore reports as closed for `spec_id`; None when lore cannot say."""
    try:
        done = runner(["record", "criteria", spec_id, "--vault", vault], stdin="")
        if done.returncode != 0:
            return None
        state = json.loads(done.stdout)
    except Exception:
        return None
    closed = state.get("closed", []) if isinstance(state, dict) else None
    return frozenset(c for c in closed if isinstance(c, str)) if isinstance(closed, list) else None


def closed_criteria(runner, vault: str, spec_id: str) -> frozenset:
    """The criteria lore reports as closed for `spec_id`; empty when lore cannot say."""
    return read_closed(runner, vault, spec_id) or frozenset()


def _read_entry(runner, vault: str, spec_id: str, key: tuple):
    """(body, revision, entry): the spec read fresh and its pending check `key`. Raises `Refusal`."""
    body, revision = _read_spec(runner, vault, spec_id)
    try:
        entries = sw.spec_entries(body)
    except Refusal:
        raise Refusal("the spec's '## Waiting' section does not parse", "malformed-section", 2)
    entry = entries.get(key)
    if entry is None:
        raise Refusal(f"no pending check for {key[0]} under task/{key[1]}", "entry-not-found", 1)
    return body, revision, entry


def _attempt(
    runner, vault: str, spec_id: str, key: tuple, shown: Shown, answer: str, notes: str, force_history_only: bool
):
    """One read, compare and write; returns the history line written, `(date, answer, words)`. Raises
    `Refusal` (`stale` when lore says the spec moved after the read) or `_AlreadyClosed`."""
    body, revision, entry = _read_entry(runner, vault, spec_id, key)
    if entry.status != "waiting" or shown.status != "waiting":
        raise Refusal(f"{key[0]} is not waiting (latest status '{entry.status}')", "entry-not-waiting", 1)
    words_now = checklist_gather._criteria(body).get(entry.criterion_id) or ""
    code = _changed(entry, words_now, shown)
    if code is not None:
        raise Refusal(f"the {code.split('-')[0]} of {key[0]} is not what was shown", code, 1)

    words = _words_for(answer, notes)
    today = waiting_gate._today()
    proposed = _append_history(body, entry, f"  - {today.isoformat()} {answer}: {words}")
    waiting_gate.certify_answer(body, proposed, today, allow_closed=True)

    history_only = answer == "failed" or force_history_only or entry.criterion_id in closed_criteria(
        runner, vault, spec_id
    )
    if history_only:
        argv = sw.update_argv(spec_id, vault, revision)
    else:
        reason = PASSED_CLOSE_REASON if answer == "passed" else CLOSED_CLOSE_REASON
        argv = [
            "record", "amend", spec_id, "--vault", vault, "--close", entry.criterion_id,
            "--initiated-by", "operator", "--reason", reason, "--base", revision,
        ]

    def refused(stderr: str) -> None:
        if history_only:
            return
        if _ALREADY_CLOSED_TEXT in stderr:
            raise _AlreadyClosed()
        if any(text in stderr for text in _CLOSE_REFUSED_TEXTS):
            raise Refusal(f"{entry.criterion_id} cannot be closed", "close-refused", 1)

    line = (today.isoformat(), answer, words)
    _guarded_write(runner, argv, vault, spec_id, revision, proposed, lambda b: _landed(b, entry, line), refused)
    return line


def _line(refusal: Refusal, criterion: str) -> str:
    return f"refused: {criterion} {refusal.reason_code} — {' '.join(safe(str(refusal)).split())}"


def save(runner, vault: str, spec_id: str, key: tuple, shown: Shown, answer: str, notes: str = "") -> SaveResult:
    """Save `answer` for the pending check `key`; see the module docstring. Never raises for an
    expected outcome."""
    criterion = key[0]
    try:
        if answer not in ANSWERS:
            raise Refusal(f"'{answer}' is not an answer", "invalid-answer", 2)
        _check_shapes(vault, spec_id, key)
        _probe(runner, amend=answer != "failed")
        force_history_only = False
        for _ in range(MAX_ATTEMPTS):
            try:
                written = _attempt(runner, vault, spec_id, key, shown, answer, notes, force_history_only)
            except _AlreadyClosed:
                force_history_only = True
                continue
            except Refusal as r:
                if r.reason_code == "stale":
                    continue
                raise
            return SaveResult(True, None, f"saved: {criterion} {answer}", written)
        raise Refusal(f"{spec_id} kept changing while {criterion} was saved", "stale", 1)
    except Refusal as r:
        return SaveResult(False, r.reason_code, _line(r, criterion))


def _put_back_attempt(
    runner, vault: str, spec_id: str, key: tuple, answer: str, written: tuple | None, refuse_closed: bool
) -> None:
    """One read, check and put-back write. Raises `Refusal` (`stale` when lore says the spec moved after
    the read)."""
    body, revision, entry = _read_entry(runner, vault, spec_id, key)
    if entry.status == "waiting":
        return
    latest = entry.history[-1] if entry.history else None
    if entry.status != answer or (written is not None and latest != written):
        raise Refusal(f"{key[0]} was answered '{entry.status}' since '{answer}' was saved", "answered-since", 1)
    if refuse_closed:
        closed = read_closed(runner, vault, spec_id)
        if closed is None:
            raise Refusal(f"lore could not say whether {entry.criterion_id} is closed now", "spec-unreadable", 2)
        if entry.criterion_id in closed:
            raise Refusal(f"{entry.criterion_id} is closed now, so {key[0]} is left as it is", "criterion-closed", 1)
    today = waiting_gate._today()
    line = (today.isoformat(), "waiting", waiting_gate.PUT_BACK_WORDS)
    proposed = _append_history(body, entry, f"  - {line[0]} waiting: {line[2]}")
    waiting_gate.certify_put_back(body, proposed, today)
    _guarded_write(
        runner, sw.update_argv(spec_id, vault, revision), vault, spec_id, revision, proposed,
        lambda b: _landed(b, entry, line),
    )


def _undo_one(
    runner, vault: str, spec_id: str, key: tuple, answer: str, written: tuple | None, refuse_closed: bool
) -> UndoResult:
    criterion = key[0]
    try:
        _check_shapes(vault, spec_id, key)
        _probe(runner, amend=False)
        for _ in range(MAX_ATTEMPTS):
            try:
                _put_back_attempt(runner, vault, spec_id, key, answer, written, refuse_closed)
            except Refusal as r:
                if r.reason_code == "stale":
                    continue
                raise
            return UndoResult(key, True, None, False, f"put back: {criterion}")
        raise Refusal(f"{spec_id} kept changing while {criterion} was put back", "stale", 1)
    except Refusal as r:
        return UndoResult(key, False, r.reason_code, r.reason_code in RERUN_CODES, _line(r, criterion))


def undo(runner, vault: str, spec_id: str, checks, *, refuse_closed: bool = False) -> list[UndoResult]:
    """Put each `(key, answer saved)` or `(key, answer saved, line written)` of `checks` back to waiting; see
    the module docstring. With
    `refuse_closed` each check's criterion is re-read just before its write and a closed one is left as it is."""
    return [_undo_one(runner, vault, spec_id, key, answer, (rest or (None,))[0], refuse_closed)
            for key, answer, *rest in checks]


def undo_blockers(runner, vault: str, spec_id: str, checks) -> tuple:
    """The criteria of `checks` closed now, each with the check that closed it; see the module
    docstring."""
    criteria = list(dict.fromkeys(key[0] for key, _ in checks))
    if not criteria:
        return ()
    closed = read_closed(runner, vault, spec_id)
    try:
        entries = sw.spec_entries(_read_spec(runner, vault, spec_id)[0])
    except Refusal:
        entries = None
    if closed is None or entries is None:
        return (Blocker(None, None, True),)
    found = []
    for criterion in criteria:
        if criterion not in closed:
            continue
        closer = next(
            (
                e
                for e in entries.values()
                if e.criterion_id == criterion and any(status in ("passed", "closed") for _, status, _ in e.history)
            ),
            None,
        )
        found.append(Blocker(criterion, closer.check if closer is not None else None))
    return tuple(found)
