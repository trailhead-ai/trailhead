#!/usr/bin/env python3
"""The text a check run shows the operator. Pure functions, no CLI, no I/O.

Each function takes data and returns text; the run's steps adapter calls them.

* `count_rows(rows)` -> (pending checks, set-aside criteria); `opening_line(pending, set_aside)` -> the first
  line of a run's first batch.
* `batch_questions(items, opening="", saved="", takeback="", undo="")` -> {"message", "questions"}, the engine's
  questions form (1-4 questions of the four choices, ids `QUESTION_IDS`); `batch_text(...)` -> the same batch
  as one message for a harness with no choice prompt. The questions form's message also carries the text reply
  shape, so a session with no choice prompt shows it too. `items` are `check_run.BatchItem`s. The message leads
  with `saved`, then `takeback`, then `undo`, then `opening`, then one block per check (criterion words, check,
  how, and the
  earlier answer when it was refused because the check changed).
* `saved_line(outcomes)` -> the line listing each answer saved and each refused, with a fixed sentence per
  refusal code; `outcomes` are (criterion id, answer, `check_run_save.SaveResult`).
* `takeback_text(spec_name, vault, closed)` -> the lore reopen command for each criterion
  (each line starts with the `operator-only:` marker the resolver uses) the batch closed and what the
  reopen costs; "" when `closed` is empty; when a name is not safe to print, a sentence per
  criterion saying the command cannot be shown, never the name. `closed` is the criteria that were
  open before the batch and closed after it, so a close that only added its history line to an already
  closed criterion is not in it.
* `undo_availability(blockers)` -> the one line saying whether undo is available for the last batch (offering it
  only when `blockers`, from `check_run_save.undo_blockers`, is empty); `undo_refusal(blockers)` -> the one
  sentence refusing an undo for those blockers; `undone_line(results)` -> the line after an undo saying which
  checks were put back and which were not (`results` are `check_run_save.UndoResult`s).
* `hold_text(saved, takeback, blockers, notice="")` -> the message held after the last batch saved something: the
  saved line, the take-back, whether undo is available (offered only when `blockers` is empty) and the stop line.
* `followup_text(items, numbers, saved="")` -> the follow-up message asking the failed checks `numbers`
  (1-based, in the batch) what failed.
* `end_report(spec_name, saved=, skipped=, closed=, stopped=, pending_left=, unsaved=, vault=, last_saved=)` -> the
  report lines for the engine's report field; no line holds a control, format or line-separator character.
  `saved` maps passed/failed/closed to counts; `unsaved` is (number, row) of failed checks left undescribed, named
  on a normal end as well as a stopped one; `last_saved` is the last batch's saved line (what was saved and each
  refused answer with its sentence), which no later batch showed, and follows the stopped lines when it is not empty.

Text from the spec (criterion words, check, how) is untrusted: it is flattened to one line, stripped of control
and format characters, cut to a fixed length and shown inside double quotes as data, never as instruction.
"""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import check_run  # noqa: E402
import words_file  # noqa: E402

QUESTION_IDS = ("q1", "q2", "q3", "q4")
CHOICES = ["passed", "failed", "close", "skip"]
CHECK_COMMAND = "/craft:checks"
MESSAGE_CUT = 500
QUESTION_CUT = 200
_CRITERION_RE = re.compile(r"AC[0-9]{1,6}")

TEXT_REPLY = (
    "Answer with one line per check: its number, then passed, failed, close or skip, then your note "
    "(for example: 1 passed looks right)."
)
STOP_FORM = "You can end the run: leave the choice empty and type stop in the words."
STOP_TEXT = "You can type stop on a line of its own to end the run."
STOP_FOLLOWUP = "You can type stop to end the run."

REFUSAL_SENTENCES = {
    "invalid-answer": "the answer was not one the run can save",
    "unsafe-name": "a name in it cannot be used safely",
    "shared-vault": "the spec is in a shared vault that cannot be written",
    "lore-too-old": "the installed lore cannot write it",
    "spec-unreadable": "the spec could not be read",
    "malformed-section": "the spec's waiting section does not parse",
    "entry-not-found": "the spec no longer holds this check",
    "entry-not-waiting": "the check is no longer waiting",
    "criterion-changed": "the criterion's words changed after you saw them",
    "check-changed": "the check changed after you saw it",
    "how-changed": "how to check it changed after you saw it",
    "words-required": "a failed answer needs words saying what failed",
    "close-refused": "lore would not close the criterion",
    "write-failed": "the write to the spec failed",
    "stale": "the spec kept changing while it was saved",
    "removed-entry": "the write would have removed a waiting entry",
    "history-rewritten": "the write would have rewritten earlier history",
    "entry-changed": "the write would have changed another entry",
    "masked-content": "the spec has masked content the write cannot pass",
    "credential-shaped-text": "your note looks like a credential",
    "control-characters": "your note holds control characters",
    "field-too-long": "your note is too long",
    "change-outside-waiting": "the write would have changed text outside the waiting section",
    "section-not-at-end": "the waiting section is not at the end of the spec",
    "malformed-prior-section": "an earlier section of the spec is malformed",
    "unterminated-masked-region": "the spec has an unterminated masked region",
    "invalid-today": "today's date could not be read",
    "answer-missing": "the answer was missing",
    "answer-adds-entry": "the write would have added an entry",
    "more-than-one-answer": "the write held more than one answer",
    "answer-not-pending-check": "the answer was not for a pending check",
    "answer-status-invalid": "the answer's status was not one the spec accepts",
    "answer-not-dated-today": "the answer's line was not dated today",
    "answer-words-required": "the answer needs words",
    "bad-building-slice": "the check's building slice is malformed",
    "bad-changed-behaviour": "the check's changed-behaviour field is malformed",
    "bad-class-link": "the check's class link is malformed",
    "bad-entry-line": "an entry line in the waiting section is malformed",
    "class-on-set-aside": "a set-aside criterion carries a class",
    "duplicate-class": "the entry names its class twice",
    "duplicate-entry": "the waiting section holds the entry twice",
    "duplicate-field": "the entry repeats a field",
    "duplicate-heading": "the spec has two waiting sections",
    "malformed-date": "a history line has a malformed date",
    "missing-changed-behaviour": "the entry has no changed-behaviour field",
    "missing-check": "the entry has no check",
    "missing-class-words": "the entry's class has no words",
    "missing-history": "the entry has no history",
    "missing-how": "the entry has no how",
    "missing-waits-on": "the set-aside entry has no waits-on",
    "unexpected-field": "the entry holds a field it should not",
    "unknown-class": "the entry names an unknown class",
    "unknown-kind": "the entry is of an unknown kind",
    "unknown-status": "the entry's latest status is unknown",
    "unmarked-prose": "the waiting section holds unmarked prose",
    "unterminated-fence": "the waiting section holds an unterminated code fence",
    "closed-wording-invalid": "the closed line's wording was not accepted",
    "closed-not-allowed": "only the check run closes a check",
    "answered-since": "the check was answered again after it was saved",
    "criterion-closed": "its criterion is closed now",
    "put-back-missing": "the put-back line was missing",
    "put-back-adds-entry": "the put-back would have added an entry",
    "more-than-one-put-back": "the write held more than one put-back",
    "put-back-not-pending-check": "the put-back was not for a pending check",
    "put-back-entry-waiting": "the check is already waiting",
    "put-back-entry-not-answered": "the check holds no answer to put back",
    "put-back-status-invalid": "the put-back line's status was not waiting",
    "put-back-not-dated-today": "the put-back line was not dated today",
    "put-back-words-invalid": "the put-back line's words were not the fixed words",
}
_GENERIC_REFUSAL = "the writer refused it"


def _clean(text, limit: int | None = None) -> str:
    flat = words_file.flatten(str(text or ""))
    if limit is not None and len(flat) > limit:
        flat = flat[:limit].rstrip() + "…"
    return flat


def _quoted(text, limit: int) -> str:
    return '"' + _clean(text, limit).replace('"', "'") + '"'


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def count_rows(rows) -> tuple[int, int]:
    kinds = [r.entry.kind for r in rows]
    pending = kinds.count(check_run.PENDING_CHECK)
    return pending, len(kinds) - pending


def opening_line(pending: int, set_aside: int) -> str:
    return (
        f"This spec has {_plural(pending, 'pending check', 'pending checks')} and "
        f"{_plural(set_aside, 'set-aside criterion', 'set-aside criteria')}."
    )


def saved_line(outcomes) -> str:
    saved, refused = [], []
    for criterion, answer, result in outcomes:
        criterion = _clean(criterion, 12)
        if result.saved:
            saved.append(f"{criterion} {_clean(answer, 12)}")
        else:
            sentence = REFUSAL_SENTENCES.get(result.code, _GENERIC_REFUSAL)
            refused.append(f"{criterion} was not saved: {sentence}.")
    parts = []
    if saved:
        parts.append(f"Saved: {', '.join(saved)}.")
    parts.extend(refused)
    return " ".join(parts)


NO_TAKE_BACK_NOTICE = (
    "Which criteria this batch closed could not be worked out, so no way to take them back is shown; "
    "check the spec's criteria by hand."
)


def _takeback_lines(spec_name, vault, closed) -> list[str]:
    printable = check_run.safe_name(spec_name) and check_run.safe_name(vault) and "/" not in vault
    lines = []
    for criterion in closed:
        if not _CRITERION_RE.fullmatch(str(criterion)):
            continue
        if not printable:
            lines.append(
                f"Taking back the close of {criterion} voids every coverage {criterion} had before the close; the "
                f"command to do it cannot be shown here because the spec or vault name is not safe to print, so "
                f"reopen {criterion} with lore record amend on the spec by hand."
            )
            continue
        command = (
            f"lore record amend {shlex.quote('spec/' + spec_name)} --vault {shlex.quote(vault)} "
            f"--initiated-by operator --reopen {criterion} --reason \"<your reason>\" < /dev/null"
        )
        lines.append(
            f"{check_run.OPERATOR_ONLY}Taking back the close of {criterion} voids every coverage "
            f"{criterion} had before the close, so it "
            f"counts as uncovered until a slice covers it again, and its closed line stays in the waiting "
            f"section, since no craft command takes a history line back. To do it, type your reason in place "
            f"of the placeholder and run: {command}"
        )
    return lines


def takeback_text(spec_name, vault, closed) -> str:
    return "\n".join(_takeback_lines(spec_name, vault, closed))


def _block(number: int, total: int, item) -> str:
    entry = item.row.entry
    lines = [
        f"Check {number} of {total}: {_clean(entry.criterion_id, 12)}",
        f"  Criterion: {_quoted(item.row.words, MESSAGE_CUT)}",
        f"  Check: {_quoted(entry.check, MESSAGE_CUT)}",
        f"  How: {_quoted(entry.how, MESSAGE_CUT)}",
    ]
    if item.earlier_answer:
        lines.append(
            f"  Your earlier answer ({_clean(item.earlier_answer, 12)}) was not saved because this check "
            f"changed after you saw it; it is asked again."
        )
    return "\n".join(lines)


def _message(items, tail: str, opening: str, saved: str, takeback: str, undo: str = "") -> str:
    total = len(items)
    head = [part for part in (saved, takeback, undo, opening) if part]
    blocks = [_block(n, total, item) for n, item in enumerate(items, 1)]
    return "\n\n".join([*head, *blocks, tail])


def _question(number: int, item) -> str:
    entry = item.row.entry
    return (
        f"Check {number} · {_clean(entry.criterion_id, 12)} — {_quoted(item.row.words, QUESTION_CUT)} — "
        f"passed, failed, close or skip?"
    )


def batch_questions(items, opening: str = "", saved: str = "", takeback: str = "", undo: str = "") -> dict:
    items = list(items)
    tail = (
        f"Answer each question with a choice, and type your note in the words. If you cannot pick choices, "
        f"type your reply instead. {TEXT_REPLY} {STOP_FORM}"
    )
    return {
        "message": _message(items, tail, opening, saved, takeback, undo),
        "questions": [
            {"id": QUESTION_IDS[n - 1], "question": _question(n, item), "options": list(CHOICES)}
            for n, item in enumerate(items, 1)
        ],
    }


def batch_text(items, opening: str = "", saved: str = "", takeback: str = "", undo: str = "") -> str:
    items = list(items)
    tail = f"{TEXT_REPLY} {STOP_TEXT}"
    return _message(items, tail, opening, saved, takeback, undo)


UNDO_OFFER = (
    "You can put the checks saved above back to waiting: type undo on a line of its own, or leave the "
    "choice empty and type undo in the words; nothing else in that reply is saved."
)
NOTHING_TO_UNDO = (
    "There is nothing to undo: the last batch has no saved check left to put back, so nothing was changed."
)
_UNDO_STAYS = (
    "every answer stays saved, and the take-back command is not an undo: it voids the coverage of the "
    "criterion it reopens and puts nothing back to waiting"
)
_CLOSER_CUT = 120


def _closed_now(blockers) -> str:
    named = []
    for blocker in blockers:
        closer = _quoted(blocker.check, _CLOSER_CUT)
        who = f"closed by the check {closer}" if blocker.check else "no check on the list closed it"
        named.append(f"{_clean(blocker.criterion, 12)} is closed now ({who})")
    return ", ".join(named)


def _cannot_say(blockers) -> bool:
    return any(b.cannot_say for b in blockers)


def undo_availability(blockers) -> str:
    if not blockers:
        return UNDO_OFFER
    if _cannot_say(blockers):
        return "Undo is not available for the last batch: lore could not say which criteria are closed."
    return f"Undo is not available for the last batch: {_closed_now(blockers)}."


def undo_refusal(blockers) -> str:
    if _cannot_say(blockers):
        why = "lore could not say which criteria are closed now"
    else:
        why = _closed_now(blockers)
    return words_file.flatten(f"Your undo was refused and nothing was changed, because {why}; {_UNDO_STAYS}.")


HOLD_UNDO_OFFER = "You can put the checks saved above back to waiting: type undo."
HOLD_STOP = "To finish the run and see the report, type stop."
HOLD_NOT_READ = "Your reply was not read: the only replies here are undo and stop. Please type undo or stop."


def hold_text(saved: str, takeback: str, blockers, notice: str = "") -> str:
    """The message held after the last batch: the saved line and take-back, whether undo is available and the way
    to stop. It has no checks and no questions."""
    offer = HOLD_UNDO_OFFER if not blockers else undo_availability(blockers)
    return "\n\n".join(part for part in (notice, saved, takeback, offer, HOLD_STOP) if part) + "\n"


def undone_line(results) -> str:
    put_back = [_clean(r.key[0], 12) for r in results if r.put_back]
    parts = [f"Put back to waiting: {', '.join(put_back)}." if put_back else "Nothing was put back."]
    for r in results:
        if not r.put_back:
            parts.append(
                f"{_clean(r.key[0], 12)} was not put back: {REFUSAL_SENTENCES.get(r.code, _GENERIC_REFUSAL)}."
            )
    return " ".join(parts)


def followup_text(items, numbers, saved: str = "") -> str:
    items = list(items)
    asked = [
        f"Check {n}, {_clean(items[n - 1].row.entry.criterion_id, 12)}: {_quoted(items[n - 1].row.words, MESSAGE_CUT)}"
        for n in numbers
    ]
    parts = [saved] if saved else []
    parts.append("These failed checks need a description of what failed:")
    parts.extend(asked)
    parts.append(
        "Everything else in this batch is already saved. Write one line per check: its number, then what "
        f"failed; leave one blank to skip it. {STOP_FOLLOWUP}"
    )
    return "\n".join(parts[:1] + [""] + parts[1:]) if saved else "\n".join(parts)


def end_report(spec_name, *, saved, skipped, closed, stopped, pending_left, unsaved, vault, last_saved="") -> list[str]:
    lines = []
    if stopped:
        lines.append("The run was stopped.")
        lines.append(f"{_plural(pending_left, 'pending check is', 'pending checks are')} still waiting.")
    if last_saved:
        lines.append(last_saved)
    kinds = [(kind, saved.get(kind, 0)) for kind in ("passed", "failed", "closed") if saved.get(kind, 0)]
    total = sum(count for _, count in kinds)
    if total:
        detail = ", ".join(f"{count} {kind}" for kind, count in kinds)
        lines.append(f"Saved {_plural(total, 'answer', 'answers')}: {detail}.")
    else:
        lines.append("Nothing was saved.")
    if skipped:
        lines.append(f"Skipped {_plural(skipped, 'check', 'checks')}.")
    for number, row in unsaved:
        lines.append(
            f"Not saved, no description given: check {number}, {_clean(row.entry.criterion_id, 12)}: "
            f"{_quoted(row.words, MESSAGE_CUT)}"
        )
    lines.extend(_takeback_lines(spec_name, vault, closed))
    if stopped:
        if check_run.safe_name(spec_name):
            lines.append(f"To carry on, run: {CHECK_COMMAND} {spec_name}")
        else:
            lines.append(f"To carry on, run {CHECK_COMMAND} again and name the spec.")
        lines.append("Skipped checks come back next time.")
    return lines
