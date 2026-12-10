#!/usr/bin/env python3
"""Check-run steps: the one script every script step and every ask render of the checks step file names.

    check_run_steps.py --repo R --run RUNID --step next|save|save-followup|undo|finish|ask-batch|ask-followup|ask-last
                       --spec S [--vault V]

The run engine runs a script step as `python <script> --repo R --run RUNID --step STEPNAME --spec SPEC [--vault V]`
and reads the `{"outcome": O}` JSON line that ends its stdout; it runs an ask step's `render` script with the same
argv and shows its whole stdout. This adapter is both. `--vault` is the vault root the run's events live in.

    next           reads the run's state file and the spec, and picks the next batch of at most four pending checks
                   (`check_run.next_batch`). Outcomes: batch, done (nothing left to ask), unreadable (the state file
                   cannot be read), failed (the spec cannot be read).
    ask-batch      render: the batch's questions (`check_run_render.batch_questions`), led by the saved line, the
                   take-back commands and, in the first batch, the opening line.
    save           reads the operator's batch reply from the answer file the engine stored, saves every passed,
                   close and failed-with-words answer (`check_run_save.save`), records every skip, writes the state
                   file and then, when failed answers carry no words, asks for them once. A reply of undo, read only
                   when the last batch saved something (or was just undone), runs `_undo` instead and saves nothing
                   else. Outcomes: next, followup, undone (the last batch was put back to waiting), refused (the reply
                   could not be read, or the undo was refused; the same checks are asked again), stopped, unreadable,
                   failed (the state file could not be written).
    ask-followup   render: the failed checks that need a description (`check_run_render.followup_text`).
    save-followup  reads the follow-up reply, saves each described failed answer and leaves a blank one unsaved and
                   not asked again. Outcomes: next, refused, stopped, unreadable, failed.
    finish         writes the end report (`check_run_render.end_report`) as `fields.report` of finish-result.json,
                   which the engine hands the session on its end action. Outcome: finished.

`_undo` is the one routine that puts the last saved batch back to waiting. It re-reads lore's closed state
(`check_run_save.undo_blockers`) and refuses the whole undo, writing nothing, when a criterion it would put back is
closed now or lore cannot say. Otherwise: the put-back set is recorded in the progress file with the batch record
kept (from then on the undo is committed and a run again does not re-read the closed state); each check gets its
waiting line; the state file drops the put-back checks from the not-asked-again set; only then are the batch record and
the undone checks dropped from the saved list. A failure a run again could fix (a lore write, the state file) is a
failed step: the run parks with the step left to run again. The put-back checks are asked first in the next batch and
the put-back set is cleared when the batch that asked them is saved.

A stop at either ask step reaches `finish`, which says the run was stopped. A state file that cannot be read, or
written, ends the run the same way with a report line naming why.

The run's state (`check-run-state.json`) holds the skipped, not-to-be-asked-again and awaiting-description checks
and is written only through `check_run_state.write_state`. Everything else the steps hand each other lives in
`check-run-progress.json`: the batch on show, the saved answers by kind, the skips, the closes and the pending
checks left without a description. Each saved key is recorded in it the moment its save succeeds, and the
criteria closed before the batch (or that lore could not say, which leaves the batch no take-back)
are kept until the batch's take-back is built, so a save step run again after a partial save keeps
every saved answer and its take-back. It is written before the state file, so an interruption
between a save and the state write leaves no answer unrecorded, and a step run again does not
save a check twice. What was saved is never read from here to decide what to ask: the spec is
read fresh for every batch.

The operator's words are read only from the engine's stored answer file, after its hash is checked against the one
the log recorded, and reach lore only on stdin. Each script step's own result is kept in the run directory as
`<step>-result.json`, `{step, outcome, fields}`. A step that cannot run is a failed step: stderr gets
`check_run_steps.py: reason-code: <code>` and the exit is 2.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import check_run  # noqa: E402
import check_run_render as render  # noqa: E402
import check_run_reply as reply  # noqa: E402
import check_run_save as save_mod  # noqa: E402
import check_run_state  # noqa: E402
import checklist_gather  # noqa: E402
import events  # noqa: E402
import followup_gather as gather  # noqa: E402
import run_dir  # noqa: E402
import spec_parts as sp  # noqa: E402
import words_file  # noqa: E402
from followup_gather import lore_runner  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_steps import StepFailed, open_run  # noqa: E402

PROG = "check_run_steps.py"
SCRIPT_STEPS = ("next", "save", "save-followup", "undo", "finish")
RENDER_STEPS = ("ask-batch", "ask-followup", "ask-last")
PROGRESS_FILE = "check-run-progress.json"
CHANGED_CODES = ("criterion-changed", "check-changed", "how-changed")
UNKNOWN = "unknown"
SAVED_AS = {"passed": "passed", "failed": "failed", "close": "closed"}


def _key(raw) -> tuple:
    return (raw[0], raw[1])


def _fresh_progress() -> dict:
    return {
        "vault": None, "opened": False, "pending_last": 0, "stopped": False, "problem": None,
        "saved": [], "skipped": [], "closed": [], "unsaved": [], "awaiting": [], "refused_as_changed": [],
        "closed_before": None, "closed_unknown": False, "carry": {"saved": "", "takeback": ""},
        "batch": {"items": [], "opening": "", "saved": "", "takeback": "", "notice": ""},
        "last_batch": [], "put_back": [], "holding": False, "undone_for": None, "hold_notice": "",
        "written": [],
    }


UNDO_FIELDS = ("last_batch", "put_back", "holding", "undone_for", "hold_notice", "written")


def _strings(entry, count: int) -> bool:
    return isinstance(entry, list) and len(entry) == count and all(isinstance(x, str) for x in entry)


def _well_shaped(doc: dict) -> bool:
    """Whether the values later steps index into have the shape the steps wrote: a safe vault name, and
    `[criterion, slice, answer]`, `[criterion, slice]` and `[criterion, slice, date, answer, words]` entries."""
    vault = doc.get("vault")
    if vault is not None and not (isinstance(vault, str) and gather._shape_ok(vault) and "/" not in vault):
        return False
    for field in ("saved", "last_batch"):
        entries = doc.get(field, [])
        if not isinstance(entries, list) or not all(
            _strings(e, 3) and e[2] in save_mod.ANSWERS for e in entries
        ):
            return False
    put_back, written = doc.get("put_back", []), doc.get("written", [])
    return (
        isinstance(put_back, list) and all(_strings(e, 2) for e in put_back)
        and isinstance(written, list) and all(_strings(e, 5) for e in written)
    )


def _load_progress(run) -> dict:
    path = run.root / PROGRESS_FILE
    if not os.path.lexists(path):
        return _fresh_progress()
    try:
        doc = json.loads(run_dir.read_regular_text(path))
    except (OSError, ValueError):
        raise StepFailed("progress-unreadable", f"{PROGRESS_FILE} is not JSON") from None
    fresh = _fresh_progress()
    old_keys = set(fresh) - set(UNDO_FIELDS)
    if not isinstance(doc, dict) or not old_keys <= set(doc) <= set(fresh):
        raise StepFailed("progress-unreadable", f"{PROGRESS_FILE} has the wrong shape")
    if not _well_shaped(doc):
        raise StepFailed("progress-unreadable", f"{PROGRESS_FILE} holds a value of the wrong shape")
    return {**fresh, **doc}


def _store_progress(run, prog: dict) -> None:
    _write(run.root / PROGRESS_FILE, prog)


def _write(path: Path, doc: dict) -> None:
    try:
        sp.write_json_atomically(str(path), doc)
    except Refusal:
        raise StepFailed("write-failed", f"{path.name} could not be written") from None


def _store_result(run, step: str, outcome: str, fields: dict | None = None) -> None:
    _write(run.root / f"{step}-result.json", {"step": step, "outcome": outcome, "fields": fields or {}})


def _read_state(run, prog: dict):
    state = check_run_state.read_state(run.root)
    if isinstance(state, check_run_state.Unreadable):
        prog["problem"] = (
            f"The run's state file could not be read ({state.reason}), so the run ended and nothing more was asked."
        )
        prog["stopped"] = True
        _store_progress(run, prog)
    return state


def _operator_answers(run) -> list:
    return [e for e in run.state.events if e["type"].split(".")[-2] == "operator-answer"]


def _latest_answer_id(run) -> list:
    """Which stored answer is the latest: its event sequence and attempt, which a later reply never repeats."""
    answers = _operator_answers(run)
    latest = max(answers, key=lambda e: (e["seq"], e.get("attempt", 0)))
    return [latest["seq"], latest.get("attempt", 0)]


def _latest_answer(run) -> tuple[str, str]:
    """(kind, words) of the latest answer the engine stored, its file checked against the recorded hash."""
    answers = _operator_answers(run)
    if not answers:
        raise StepFailed("no-answer", "no answer was recorded for this ask")
    data = max(answers, key=lambda e: (e["seq"], e.get("attempt", 0)))["data"]
    path = (run.root / str(data.get("answerpath", ""))).resolve()
    if not (path.is_file() and (run.root.resolve() / "answers") in path.parents):
        raise StepFailed("answer-unreadable", "the stored answer is not where the engine keeps answers")
    try:
        raw = path.read_bytes()
    except OSError:
        raise StepFailed("answer-unreadable", "the stored answer could not be read") from None
    if events.short_hash(raw) != data.get("answersha"):
        raise StepFailed("operator-answer-tampered", "the stored answer no longer matches the hash the run recorded")
    return data["akind"], raw.decode("utf-8", errors="replace")


def _row(item: dict):
    shown = item["shown"]
    entry = SimpleNamespace(criterion_id=item["key"][0], check=shown["check"], how=shown["how"])
    return SimpleNamespace(entry=entry, words=shown["criterion_words"])


def _batch_items(prog: dict) -> list:
    return [check_run.BatchItem(_row(i), i["earlier"]) for i in prog["batch"]["items"]]


# -- next ----------------------------------------------------------------------------------------------------


def _next(run, runner) -> str:
    prog = _load_progress(run)
    state = _read_state(run, prog)
    if isinstance(state, check_run_state.Unreadable):
        return "unreadable"
    try:
        rows, _, label = checklist_gather.gather_spec(runner, run.spec)
    except checklist_gather.GatherFailed as failed:
        prog["problem"] = f"The spec could not be read ({failed.reason}), so the run ended."
        prog["stopped"] = True
        _store_progress(run, prog)
        return "failed"
    prog["vault"] = label.split("/")[0]
    pending, set_aside = render.count_rows(rows)
    prog["pending_last"] = pending
    refused = {_key(r): r[2] for r in prog["refused_as_changed"]}
    put_back = {_key(k) for k in prog["put_back"]}
    batch = check_run.next_batch(
        rows, state.skipped, state.not_to_ask_again, state.awaiting_description, refused, put_back
    )
    prog["holding"] = batch.finished and bool(prog["last_batch"])
    if batch.finished:
        _store_progress(run, prog)
        return "hold" if prog["holding"] else "done"
    prog["batch"] = {
        "items": [
            {"key": list(check_run.check_key(i.row)), "shown": save_mod.shown_of(i.row)._asdict(),
             "earlier": i.earlier_answer}
            for i in batch.items
        ],
        "opening": "" if prog["opened"] else render.opening_line(pending, set_aside),
        "saved": prog["carry"]["saved"], "takeback": prog["carry"]["takeback"], "notice": "",
    }
    prog["opened"] = True
    prog["carry"] = {"saved": "", "takeback": ""}
    _store_progress(run, prog)
    return "batch"


# -- saving --------------------------------------------------------------------------------------------------


def _apply_saves(run, runner, prog: dict, jobs: list) -> tuple[list, set, list, bool]:
    """Save each job `(key, shown, answer, note)`; returns the saved-line outcomes, the keys to ask no more, the
    criteria the jobs closed and whether lore could not say which criteria the batch closed."""
    spec_id = f"spec/{run.spec}"
    vault = prog["vault"]
    if prog["closed_before"] is None:
        read = save_mod.read_closed(runner, vault, spec_id)
        prog["closed_before"] = UNKNOWN if read is None else sorted(read)
        _store_progress(run, prog)
    done = {_key(s): s[2] for s in prog["saved"]}
    outcomes, settled = [], set()
    for key, shown, answer, note in jobs:
        if key in done:
            result = save_mod.SaveResult(True, None, f"saved: {key[0]} {done[key]}")
            answer = done[key]
        else:
            result = save_mod.save(runner, vault, spec_id, key, shown, answer, note)
        outcomes.append((key[0], answer, result))
        if result.saved:
            if key not in done:
                prog["saved"].append([key[0], key[1], answer])
                if result.written is not None:
                    prog["written"] = [w for w in prog["written"] if _key(w) != key]
                    prog["written"].append([key[0], key[1], *result.written])
                _store_progress(run, prog)
            prog["refused_as_changed"] = [r for r in prog["refused_as_changed"] if _key(r) != key]
            settled.add(key)
        elif result.code in CHANGED_CODES:
            prog["refused_as_changed"] = [r for r in prog["refused_as_changed"] if _key(r) != key]
            prog["refused_as_changed"].append([key[0], key[1], answer])
        else:
            settled.add(key)
    after = save_mod.read_closed(runner, vault, spec_id)
    ours = {criterion for criterion, answer, result in outcomes if result.saved and answer in ("passed", "closed")}
    closed_now = [] if after is None or prog["closed_before"] == UNKNOWN else sorted(
        (after - set(prog["closed_before"])) & ours
    )
    unknown = bool(ours) and (after is None or prog["closed_before"] == UNKNOWN)
    prog["closed_unknown"] = prog["closed_unknown"] or unknown
    prog["closed"] = sorted({*prog["closed"], *closed_now})
    return outcomes, settled, closed_now, unknown


def _write_state(run, prog: dict, new_state, before_rename) -> bool:
    try:
        check_run_state.write_state(run.root, new_state, before_rename)
    except check_run_state.StateWriteError:
        prog["problem"] = ("The run's state file could not be written, so the run stopped; the answers already "
                           "saved stay saved.")
        prog["stopped"] = True
        _store_progress(run, prog)
        return False
    return True


def _record_batch(prog: dict) -> None:
    """The last batch record: the checks of the batch on show that are saved, with the answer saved for each."""
    shown = {_key(i["key"]) for i in prog["batch"]["items"]}
    prog["last_batch"] = [list(s) for s in prog["saved"] if _key(s) in shown]
    prog["put_back"] = []


def _carry(prog: dict, run, outcomes: list, closed_now: list, unknown: bool) -> None:
    prog["carry"]["saved"] = render.saved_line(outcomes)
    take = "\n".join(
        t for t in (render.takeback_text(run.spec, prog["vault"] or "", closed_now),
                    render.NO_TAKE_BACK_NOTICE if unknown else "") if t
    )
    prog["carry"]["takeback"] = "\n".join(t for t in (prog["carry"]["takeback"], take) if t)
    prog["closed_before"] = None


def _notice(read) -> str:
    return words_file.flatten(f"Your reply was not read: {read.reason}. {read.ask_again}.")


def _save(run, runner, before_rename) -> str:
    prog = _load_progress(run)
    state = _read_state(run, prog)
    if isinstance(state, check_run_state.Unreadable):
        return "unreadable"
    _, text = _latest_answer(run)
    items = prog["batch"]["items"]
    can_undo = bool(prog["last_batch"] or prog["put_back"] or _undone_here(run, prog))
    read = reply.read_batch_reply(text, render.QUESTION_IDS[: len(items)], allow_undo=can_undo)
    if isinstance(read, reply.Stopped):
        prog["stopped"] = True
        _store_progress(run, prog)
        return "stopped"
    if isinstance(read, reply.Refused):
        prog["batch"]["notice"] = _notice(read)
        _store_progress(run, prog)
        return "refused"
    if isinstance(read, reply.Undo):
        return _undo(run, runner, prog, state, before_rename)
    wait = reply.needing_description(read.answers)
    jobs, skips = [], set()
    for number, (item, answer) in enumerate(zip(items, read.answers), 1):
        key, shown = _key(item["key"]), save_mod.Shown(**item["shown"])
        if answer.kind == "skip":
            skips.add(key)
        elif number not in wait:
            jobs.append((key, shown, SAVED_AS[answer.kind], answer.note))
    outcomes, settled, closed_now, unknown = _apply_saves(run, runner, prog, jobs)
    awaiting = {_key(items[n - 1]["key"]) for n in wait}
    prog["skipped"] = sorted({*map(tuple, prog["skipped"]), *skips})
    prog["awaiting"] = [[n, items[n - 1]["key"]] for n in wait]
    _carry(prog, run, outcomes, closed_now, unknown)
    _record_batch(prog)
    _store_progress(run, prog)
    new = check_run_state.RunState(
        state.skipped | skips, state.not_to_ask_again | settled, state.awaiting_description | awaiting
    )
    if not _write_state(run, prog, new, before_rename):
        return "failed"
    return "followup" if wait else "next"


def _save_followup(run, runner, before_rename) -> str:
    prog = _load_progress(run)
    state = _read_state(run, prog)
    if isinstance(state, check_run_state.Unreadable):
        return "unreadable"
    _, text = _latest_answer(run)
    asked = {n: _key(key) for n, key in prog["awaiting"]}
    read = reply.read_followup_reply(text, tuple(asked))
    if isinstance(read, reply.Stopped):
        prog["stopped"] = True
        _store_progress(run, prog)
        return "stopped"
    if isinstance(read, reply.Refused):
        prog["batch"]["notice"] = _notice(read)
        _store_progress(run, prog)
        return "refused"
    shown = {_key(i["key"]): save_mod.Shown(**i["shown"]) for i in prog["batch"]["items"]}
    jobs = [(asked[n], shown[asked[n]], "failed", words) for n, words in sorted(read.descriptions.items())]
    outcomes, settled, closed_now, unknown = _apply_saves(run, runner, prog, jobs)
    blanks = {asked[n] for n in read.unsaved}
    prog["unsaved"] += [[n, list(asked[n])] for n in read.unsaved]
    prog["awaiting"] = []
    on_show = {_key(i["key"]) for i in prog["batch"]["items"]}
    now = {key for key in (_key(s) for s in prog["saved"]) if key in asked.values()}
    earlier = [
        (s[0], s[2], save_mod.SaveResult(True, None, f"saved: {s[0]} {s[2]}"))
        for s in prog["saved"] if _key(s) in on_show and _key(s) not in now
    ]
    _carry(prog, run, [*earlier, *outcomes], closed_now, unknown)
    prog["batch"]["notice"] = ""
    _record_batch(prog)
    _store_progress(run, prog)
    new = check_run_state.RunState(
        state.skipped, state.not_to_ask_again | settled | blanks, state.awaiting_description - set(asked.values())
    )
    if not _write_state(run, prog, new, before_rename):
        return "failed"
    return "next"


# -- undoing -------------------------------------------------------------------------------------------------


def _notice_to(prog: dict, hold: bool, text: str) -> None:
    if hold:
        prog["hold_notice"] = text
    else:
        prog["batch"]["notice"] = text


def _undone_here(run, prog: dict) -> bool:
    """Whether the latest answer is the one whose undo has finished, so a run again reaches `undone`."""
    return prog["undone_for"] is not None and prog["undone_for"] == _latest_answer_id(run)


def _undo_checks(prog: dict) -> list:
    return [(_key(s), s[2]) for s in prog["last_batch"]]


def _undo_written(prog: dict) -> list:
    """`_undo_checks` with the history line this run wrote for each check, where the progress file holds it."""
    written = {_key(w): tuple(w[2:]) for w in prog["written"]}
    return [(key, answer, *([written[key]] if key in written else [])) for key, answer in _undo_checks(prog)]


def _undo_blockers(run, runner, prog: dict) -> tuple:
    """Lore's answer, read now, to whether the last batch can be undone (`check_run_save.undo_blockers`)."""
    return save_mod.undo_blockers(runner, prog["vault"], f"spec/{run.spec}", _undo_checks(prog))


def _undo_availability(run, runner, prog: dict) -> str:
    """The line a batch prompt shows about undo: empty when the last batch saved nothing."""
    if not prog["last_batch"]:
        return ""
    return render.undo_availability(_undo_blockers(run, runner, prog))


def _undo_step(run, runner, before_rename) -> str:
    """The reply to the hold after the last batch: undo puts the last batch back, anything else but stop is refused."""
    prog = _load_progress(run)
    state = _read_state(run, prog)
    if isinstance(state, check_run_state.Unreadable):
        return "unreadable"
    _, text = _latest_answer(run)
    read = reply.read_batch_reply(text, (), allow_undo=True)
    if isinstance(read, reply.Undo):
        return _undo(run, runner, prog, state, before_rename, hold=True)
    if isinstance(read, reply.Stopped):
        return "stopped"
    prog["hold_notice"] = render.HOLD_NOT_READ
    _store_progress(run, prog)
    return "refused"


def _undo(run, runner, prog: dict, state, before_rename, hold: bool = False) -> str:
    """Put the last saved batch back to waiting; the outcome is `undone` or `refused`. A failure a run again
    could fix raises `StepFailed`, which parks the run with this step left to run again."""
    if not prog["last_batch"]:
        if _undone_here(run, prog):
            return "undone"
        _notice_to(prog, hold, render.NOTHING_TO_UNDO)
        _store_progress(run, prog)
        return "refused"
    checks = _undo_checks(prog)
    if not prog["put_back"]:
        blockers = _undo_blockers(run, runner, prog)
        if blockers:
            _notice_to(prog, hold, render.undo_refusal(blockers))
            _store_progress(run, prog)
            return "refused"
        prog["put_back"] = [list(key) for key, _ in checks]
        _store_progress(run, prog)
    results = save_mod.undo(
        runner, prog["vault"], f"spec/{run.spec}", _undo_written(prog), refuse_closed=True
    )
    for result in results:
        if result.rerun and not result.put_back:
            raise StepFailed(result.code, f"{result.key[0]} could not be put back; run the step again")
    put_back = {r.key for r in results if r.put_back}
    new = state._replace(not_to_ask_again=state.not_to_ask_again - put_back)
    try:
        check_run_state.write_state(run.root, new, before_rename)
    except check_run_state.StateWriteError:
        raise StepFailed("write-failed", "the state file could not be written; run the step again") from None
    prog["put_back"] = [list(key) for key in sorted(put_back, key=lambda k: (k[0], k[1] or ""))]
    prog["saved"] = [s for s in prog["saved"] if _key(s) not in put_back]
    prog["written"] = [w for w in prog["written"] if _key(w) not in put_back]
    prog["last_batch"] = []
    prog["undone_for"] = _latest_answer_id(run)
    prog["carry"]["saved"] = render.undone_line(results)
    prog["hold_notice"] = ""
    _store_progress(run, prog)
    return "undone"


# -- finishing -----------------------------------------------------------------------------------------------


def _stop_answered(run) -> bool:
    return any(e["data"].get("akind") == "stop" for e in _operator_answers(run))


def _finish(run, runner) -> list[str]:
    prog = _load_progress(run)
    stopped = bool(prog["stopped"] or prog["problem"] or (_stop_answered(run) and not prog["holding"]))
    try:
        rows, _, _ = checklist_gather.gather_spec(runner, run.spec)
        pending_left = render.count_rows(rows)[0]
        by_key = {check_run.check_key(r): r for r in rows}
    except checklist_gather.GatherFailed:
        pending_left, by_key = prog["pending_last"], {}
    saved = {}
    final = {_key(s): s[2] for s in prog["saved"]}
    for answer in final.values():
        saved[answer] = saved.get(answer, 0) + 1
    unsaved = [(n, by_key[_key(k)]) for n, k in [*prog["unsaved"], *prog["awaiting"]] if _key(k) in by_key]
    shown_in_followup = bool(prog["awaiting"]) and not prog["problem"]
    lines = render.end_report(
        run.spec, saved=saved, skipped=len(prog["skipped"]), closed=prog["closed"], stopped=stopped,
        pending_left=pending_left, unsaved=unsaved, vault=prog["vault"] or "",
        last_saved="" if shown_in_followup else prog["carry"]["saved"],
    )
    if prog["closed_unknown"]:
        lines.append(render.NO_TAKE_BACK_NOTICE)
    return [prog["problem"], *lines] if prog["problem"] else lines


# -- rendering -----------------------------------------------------------------------------------------------


def _render(run, runner, step: str) -> str:
    prog = _load_progress(run)
    batch = prog["batch"]
    items = _batch_items(prog)
    if step == "ask-batch":
        saved = " ".join(t for t in (batch["notice"], batch["saved"]) if t)
        undo = _undo_availability(run, runner, prog)
        return json.dumps(render.batch_questions(items, batch["opening"], saved, batch["takeback"], undo))
    if step == "ask-last":
        blockers = _undo_blockers(run, runner, prog)
        return render.hold_text(prog["carry"]["saved"], prog["carry"]["takeback"], blockers, prog["hold_notice"])
    numbers = [n for n, _ in prog["awaiting"]]
    saved = "\n\n".join(t for t in (batch["notice"], prog["carry"]["saved"]) if t)
    return render.followup_text(items, numbers, saved) + "\n"


def _parse(argv: list[str]):
    class _P(argparse.ArgumentParser):
        def error(self, message):
            raise StepFailed("usage", message)

    ap = _P(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--step", required=True, choices=(*SCRIPT_STEPS, *RENDER_STEPS))
    ap.add_argument("--spec", required=True)
    ap.add_argument("--vault")
    return ap.parse_args(argv)


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None,
         before_rename=None) -> int:
    runner = runner or lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner, hostname=hostname)
        if run.spec != a.spec.removeprefix("spec/"):
            raise StepFailed("spec-mismatch", "the run was opened for a different spec")
        if a.step in RENDER_STEPS:
            sys.stdout.write(_render(run, runner, a.step))
            return 0
        if a.step == "next":
            outcome = _next(run, runner)
        elif a.step == "save":
            outcome = _save(run, runner, before_rename)
        elif a.step == "save-followup":
            outcome = _save_followup(run, runner, before_rename)
        elif a.step == "undo":
            outcome = _undo_step(run, runner, before_rename)
        else:
            outcome = "finished"
            _store_result(run, a.step, outcome, {"report": _finish(run, runner)})
        if a.step != "finish":
            _store_result(run, a.step, outcome)
    except StepFailed as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: {failed.code}", file=sys.stderr)
        return 2
    print(f"{a.step}: {outcome}")
    print(json.dumps({"outcome": outcome}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
