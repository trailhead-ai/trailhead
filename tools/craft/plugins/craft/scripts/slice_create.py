#!/usr/bin/env python3
"""Slice create: applies a confirmed slice proposal to the vault, and makes a no-proposal end's writes.

    slice_create.py plan   --spec S --proposal F --dir DIR [--run RUNID] [--answer-file A --answer-sha H]... [--vault V]
    slice_create.py create --spec S --proposal F --dir DIR --run RUNID [--answer-file A --answer-sha H]... [--vault V]
                           [--repo R]
    slice_create.py finish --spec S --result complete|waiting|stopped [--reason-file F] [--repo R] [--vault V]

`S` is a bare spec name or `spec/<name>` (shape-checked; give a value starting with `-` as `--spec=<value>`).
`DIR` is the run directory: `create` keeps its intent log there (`create-intent.jsonl`) and the files it hands
the writers it calls. `RUNID` is the run's id (events.RUNID_RE); the parent `create` makes carries the label
`craft/slice-run=<RUNID>`, so a re-run for the same run adopts it. When `--repo R` is a camp workspace root
and the spec's `## Maturity` stamp names exactly one of the members the workspace lists directly under it (the
rule plan uses to pick its target repository), the parent also carries `craft/member=<that member>`, which
execute reads as the member to build in; a stamp naming none or several of them, no `--repo`, or an `R` that is not
a workspace root gives no such label. Nothing is written before the operator
confirms: the session runs `plan` first and shows its list, `create` after the confirmation, and `finish` only
after the operator confirms a no-proposal end.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome, a refusal and
a stale spec included. Exit 2 (stderr `slice_create.py: reason-code: ...`) is a script that could not run or a
failure after a write began (the message then says how many writes had landed; a re-run resumes).

    plan      `outcome: plan` and one `write: <kind> | <record> | <detail>` line per write `create` would make now.
              It writes nothing, so a record's revision is the same after it. `stale` and `refused` as below.
    create    `outcome: created` (or `adopted`, when a parent carrying this run's label already exists), `parent:
              task/<name>` and the `write:` lines of the writes this run made. `outcome: stale` with one `changed:
              <what>` line and a `remedy:`, creating nothing, when the spec's revision is not the snapshot's (or one
              the intent log shows this run produced), or the set of open slice parents differs from the snapshot's
              (`spec content: ...`, `slice opened: task/<n>`, `slice closed: task/<n>`; a parent this run created is
              not counted). `outcome: refused` with `reason-code:` and `remedy:` for a proposal the spec cannot back,
              before anything is written: invalid-proposal, invalid-name, unsafe-text, criteria-not-quoted,
              criterion-not-found, criterion-quoted-differently, set-aside-also-covered, close-not-stuck,
              adopted-parent-differs, fold-not-open, plus the covers gate's, the ledger and candidate-set gates', and
              the writers' own codes (a refusal here has written nothing). An invalid-proposal refusal adds a
              `detail:` line saying what is wrong with the proposal, in words that are all the code's own.
    finish    `outcome: finished`, `result: <r>` and the `write:` lines. `complete` writes the label
              `craft/slice-loop=complete` and refuses `not-complete` unless slice_prepare.py would say the spec is
              complete (a spec whose status is already complete is not written); `waiting` writes nothing; `stopped`
              needs `--reason-file` (one line, at most 500 characters; `reason-required` without it) and writes
              the label `craft/slice-loop=stopped` and a note under `## Slice Notes` placed by spec_write.py through
              `lore record amend`, before any `## Waiting` section.

The writes of `create`, in this order: `close-stuck` (per stuck parent: the waiting entry on the spec and the
parent's coverage moved to pending checks, through pending_check.py), `ledger-reconcile` (the ledger lines of done
slices that lack one, certified by the ledger and candidate-set gates), `entry-drop|entry-restore|entry-keep`
(found_work.py's `entry`, session `slice`), `set-aside` (set_aside.py), `clear-loop-label` (an earlier
`craft/slice-loop` label comes off), `create-parent` and `fold-entries` (found_work.py `fold` into the new parent).
The close performs the writes pending_check.py makes; the push and the parent's `done` status stay with the
orchestrating session.

Replay. Before each write `create` appends an `intent` line to the intent log (the write's key, and each record's
revision before), and after it a `done` line (each record's revision after). The key carries a digest of the
proposal, so a different proposal in the same run directory is never mistaken for this one. A re-run accepts the
spec revisions the log shows this run produced, so a kill between writes resumes with no `stale`; an `intent`
with no `done` (killed inside a write) is closed when the write's own state check (ledger, drop, fold, set-aside
and close entries present) shows it landed, and otherwise its unexplained revision reads as `stale`. Every write
is idempotent, so a re-run repeats none of the work already on the vault. The revisions before each write are the
undo path: lore's history holds each record's earlier body.

The proposal file is one JSON object with exactly these keys (an unknown or a missing key is refused
`invalid-proposal`):

    spec                 the bare spec name
    snapshot             {spec, spec_revision, open_slice_parents}: the `snapshot` of slice-inputs.json, unchanged
    title                one line, at most 120 characters
    claim                one line, at most 500 characters: the confirmed value claim, written word for word
    enumerated_states    null, or markdown for the parent's `## Enumerated states` section (no `#`/`##` lines; its
                         lines are split on newline alone, so any other line break is refused `unsafe-text`)
    criteria             [{id, text}]: each covered or partly covered criterion with its own words as
                         `spec_parts.py criteria` prints them; exactly the ids of covers and partial_covers
    covers, partial_covers   lists of `ACn`, no repeats, no id in both
    folds                list of `F<n>` the slice folds
    fold_reason          null when folds is empty, else one line naming the overlapping path (at most
                         followups.REASON_MAX characters, the follow-ups format's limit on a reason)
    entry_moves          [{transition, parent, entries, reason, operator_answer}]: transition `drop`, `restore` or
                         `keep`; parent `task/<name>`; entries a list of `F<n>`; operator_answer null or a string
                         that equals (whitespace aside) an answer the operator gave in this run, read from the
                         files `--answer-file` names (once per stored answer, oldest first; each file's
                         `--answer-sha` is the hash the run recorded for it, and the hashes are given for every
                         file or for none). The move records the stored words it matched. A proposal never
                         supplies an answer of its own: one no stored answer holds is refused
                         `operator-answer-not-recorded`.
    set_asides           [{criterion, waits_on}] as set_aside.py reads them
    close_stuck          [{parent, entries}]: parent `task/<name>` of an open slice stuck only on its manual check,
                         entries [{criterion, check, how, changed_behaviour}] as pending_check.py reads them

Title, claim, fold_reason and each line of enumerated_states are refused `unsafe-text` when the credential scrub or
the control-character neutraliser would change them: the claim is never altered on its way to the record.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import candidate_set  # noqa: E402
import checklist_gather  # noqa: E402
import covers_gate  # noqa: E402
import events  # noqa: E402
import followup_gather as gather  # noqa: E402
import followups  # noqa: E402
import found_work  # noqa: E402
import pending_check  # noqa: E402
import plan_prepare  # noqa: E402
import set_aside  # noqa: E402
import slice_prepare as prep  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe  # noqa: E402

PROG = "slice_create.py"
INTENT_FILE = "create-intent.jsonl"
LOOP_LABEL = "craft/slice-loop"
MEMBER_LABEL = "craft/member"
#: The shape execute's preflight accepts in a craft/member label; a member named otherwise gets no label.
SAFE_MEMBER = re.compile(r"^[A-Za-z0-9._-]+$")
NOTES_SECTION = "Slice Notes"
MAX_PROPOSAL_BYTES = 256 * 1024
MAX_REASON_CHARS = 500
_AC_RE = re.compile(r"AC[1-9][0-9]{0,8}")
_F_RE = re.compile(r"F[1-9][0-9]*")
_TASK_RE = re.compile(r"task/([A-Za-z0-9._/-]+)")
_REVISION_RE = re.compile(r"[0-9a-f]{64}")
_STATE_HEADING_RE = re.compile(r"^ {0,3}#{1,2}(?:[ \t]|\Z)")
_STATE_FIELD_RE = re.compile(r"^ {0,3}(?:\*\*[^*\n]+:\*\*|-[ \t]+\*\*AC[0-9]+\*\*[ \t]*\u2014)")
_LINE_BREAKS = "\n\r\x0b\x0c\x85  "
_TRANSITIONS = ("drop", "restore", "keep")
REMEDIES = {
    "invalid-proposal": "the proposal does not have the shape slice_create.py reads; propose again",
    "unsafe-text": "reword the text in plain words, with no credential-like string and no line break; a long "
    "path reads as credential-like when a directory in it has capitals or digits, so name a shorter part of it",
    "criteria-not-quoted": "quote exactly the criteria the slice covers or partly covers, each with its own words",
    "criterion-not-found": "name only criteria the spec holds; propose again from the spec as it is now",
    "criterion-quoted-differently": "quote each criterion in the spec's own words; propose again",
    "set-aside-also-covered": "a criterion cannot be both set aside and covered; propose again",
    "close-not-stuck": "that slice is no longer stuck on its manual check alone; propose again",
    "adopted-parent-differs": "the slice this run already created differs from this proposal; settle that slice first",
    "operator-answer-tampered": "a stored answer changed after the operator gave it; ask them again",
    "operator-answer-not-recorded": "an operator_answer must be words the operator gave in this run; propose "
    "again with the words of the answer that ruled on the entry",
    "fold-not-open": "fold only entries that are open and not awaiting the operator; propose again",
    "not-complete": "the spec cannot be certified complete; run prepare again",
    "reason-required": "give the reason the loop stopped in --reason-file",
}
_DEFAULT_REMEDY = "correct the record the code names, then run the step again"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


# --- the proposal ---------------------------------------------------------------


def _bad(what: str) -> Refusal:
    return Refusal(f"the proposal is not usable: {what}", "invalid-proposal", 1)


def _exact(value, keys: tuple[str, ...], where: str) -> dict:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise _bad(f"{where} must be an object with exactly {', '.join(keys)}")
    return value


def _list(value, where: str) -> list:
    if not isinstance(value, list):
        raise _bad(f"{where} must be a list")
    return value


def _ids(value, pattern: re.Pattern, where: str) -> list[str]:
    ids = _list(value, where)
    if not all(isinstance(i, str) and pattern.fullmatch(i) for i in ids) or len(set(ids)) != len(ids):
        raise _bad(f"{where} must hold distinct identifiers of the {pattern.pattern} shape")
    return ids


def _text(value, where: str, limit: int) -> str:
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > limit:
        raise _bad(f"{where} must be a non-empty string of at most {limit} characters with no outer space")
    if any(ch in value for ch in _LINE_BREAKS) or safe(value) != value:
        raise Refusal(
            f"{where} carries a line break, a control character or a credential-like string", "unsafe-text", 1
        )
    return value


def _name(value, where: str) -> str:
    if not isinstance(value, str) or not gather._shape_ok(value):
        raise _bad(f"{where} must be a safe record name")
    return value


def _task(value, where: str) -> str:
    match = _TASK_RE.fullmatch(value) if isinstance(value, str) else None
    if match is None or not gather._shape_ok(match.group(1)):
        raise _bad(f"{where} must be task/<name>")
    return match.group(1)


@dataclass(frozen=True)
class Proposal:
    spec: str
    snapshot: dict
    title: str
    claim: str
    states: str | None
    criteria: dict[str, str]
    covers: list[str]
    partial: list[str]
    folds: list[str]
    fold_reason: str | None
    moves: list[dict]
    set_asides: list[dict]
    closes: list[dict]
    digest: str


MAX_ANSWER_BYTES = 64 * 1024


def read_recorded_answer(path: str, recorded_sha: str | None = None) -> str | None:
    """One stored answer as text, or None when it cannot be read. When the run's recorded hash of the answer is
    given, a file that no longer hashes to it is refused `operator-answer-tampered`."""
    try:
        raw = Path(path).read_bytes()
        if recorded_sha is not None and events.short_hash(raw) != recorded_sha:
            raise Refusal(
                "the stored answer no longer matches the hash the run recorded", "operator-answer-tampered", 1
            )
        if len(raw) > MAX_ANSWER_BYTES:
            return None
        return raw.decode("utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def read_recorded_answers(paths: list[str], recorded_shas: list[str]) -> list[str]:
    """The text of every stored answer that can be read, in the order given. Every file is checked against its
    recorded hash, so one altered answer refuses the whole set; hashes are given for every file or for none."""
    if recorded_shas and len(recorded_shas) != len(paths):
        raise Refusal("give an --answer-sha for every --answer-file, or for none", "invalid-arguments", 2)
    shas = recorded_shas or [None] * len(paths)
    texts = [read_recorded_answer(path, sha) for path, sha in zip(paths, shas)]
    return [t for t in texts if t is not None]


def _same_words(a: str, b: str) -> bool:
    return " ".join(a.split()) == " ".join(b.split())


def check_file(path: Path) -> tuple[str, str] | None:
    """The proposal file's shape, as the run's report check asks for it: None when `load_proposal` reads it, or
    (reason-code, reason) when it refuses. Only the shape is judged: an `operator_answer` is checked against the
    run's stored answers by `plan`, and the spec is not read."""
    try:
        load_proposal(str(path), check_answer=False)
    except Refusal as r:
        return r.reason_code, str(r)
    return None


def load_proposal(path: str, recorded_answers: list[str] | None = None, *, check_answer: bool = True) -> Proposal:
    try:
        raw_bytes = Path(path).read_bytes()
        if len(raw_bytes) > MAX_PROPOSAL_BYTES:
            raise _bad("the file is over the size cap")
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise _bad("the file is not readable JSON")
    keys = (
        "spec", "snapshot", "title", "claim", "enumerated_states", "criteria", "covers", "partial_covers",
        "folds", "fold_reason", "entry_moves", "set_asides", "close_stuck",
    )
    raw = _exact(raw, keys, "the proposal")
    spec = _name(raw["spec"], "spec")
    snap = _exact(raw["snapshot"], ("spec", "spec_revision", "open_slice_parents"), "snapshot")
    if snap["spec"] != spec or not (
        isinstance(snap["spec_revision"], str) and _REVISION_RE.fullmatch(snap["spec_revision"])
    ):
        raise _bad("the snapshot is not this spec's")
    snap["open_slice_parents"] = [
        _name(n, "open_slice_parents") for n in _list(snap["open_slice_parents"], "open_slice_parents")
    ]
    states = raw["enumerated_states"]
    if states is not None:
        if not isinstance(states, str) or not states.strip() or len(states) > 4000:
            raise _bad("enumerated_states must be null or a non-empty string")
        for line in states.split("\n"):
            if (
                _STATE_HEADING_RE.match(line) or _STATE_FIELD_RE.match(line) or safe(line) != line
                or any(ch in line for ch in _LINE_BREAKS)
            ):
                raise Refusal("enumerated_states holds a heading or field line, a line break other than a newline, a "
                              "control character or a credential-like string", "unsafe-text", 1)
    criteria = {}
    for item in _list(raw["criteria"], "criteria"):
        item = _exact(item, ("id", "text"), "a criteria item")
        if not (isinstance(item["id"], str) and _AC_RE.fullmatch(item["id"]) and isinstance(item["text"], str)):
            raise _bad("a criteria item needs an ACn id and its text")
        if item["id"] in criteria:
            raise _bad("criteria repeats an id")
        criteria[item["id"]] = item["text"]
    covers = _ids(raw["covers"], _AC_RE, "covers")
    partial = _ids(raw["partial_covers"], _AC_RE, "partial_covers")
    if set(covers) & set(partial):
        raise _bad("a criterion is both covered and partly covered")
    folds = _ids(raw["folds"], _F_RE, "folds")
    fold_reason = raw["fold_reason"]
    if bool(folds) != (fold_reason is not None):
        raise _bad("fold_reason is required with folds and null without")
    if fold_reason is not None:
        _text(fold_reason, "fold_reason", followups.REASON_MAX)
    moves = []
    for item in _list(raw["entry_moves"], "entry_moves"):
        item = _exact(item, ("transition", "parent", "entries", "reason", "operator_answer"), "an entry move")
        if item["transition"] not in _TRANSITIONS:
            raise _bad("an entry move needs a transition of drop, restore or keep and a reason")
        _text(item["reason"], "an entry move's reason", MAX_REASON_CHARS)
        if item["operator_answer"] is not None and not isinstance(item["operator_answer"], str):
            raise _bad("operator_answer must be null or a string")
        matched = None
        if check_answer and item["operator_answer"] is not None:
            matched = next((a for a in recorded_answers or [] if _same_words(item["operator_answer"], a)), None)
            if matched is None:
                raise Refusal(
                    "an entry move carries an operator_answer no answer the run stored holds",
                    "operator-answer-not-recorded", 1,
                )
        doc = {
            "transition": item["transition"], "parent": f"task/{_task(item['parent'], 'parent')}",
            "spec": f"spec/{spec}",
            "entries": _ids(item["entries"], _F_RE, "entries") or None,
            "reason": item["reason"],
        }
        if doc["entries"] is None:
            raise _bad("an entry move names at least one entry")
        if item["operator_answer"] is not None:
            doc["operator_answer"] = matched if check_answer else item["operator_answer"]
        try:
            found_work.build_moves(json.dumps(doc))
        except found_work.Refusal as r:
            raise Refusal(f"an entry move is refused: {r}", r.reason_code, 1)
        moves.append(doc)
    asides = []
    for item in _list(raw["set_asides"], "set_asides"):
        asides.append(_exact(item, ("criterion", "waits_on"), "a set-aside"))
    if asides:
        sw.require_utf8_text(asides)
        set_aside._refuse_unfit_text(asides)
        if not all(
            isinstance(a["criterion"], str) and _AC_RE.fullmatch(a["criterion"]) and isinstance(a["waits_on"], str)
                   and a["waits_on"].strip() for a in asides) or len({a["criterion"] for a in asides}) != len(asides):
            raise _bad("each set-aside needs a distinct ACn criterion and a non-empty waits_on")
    closes = []
    for item in _list(raw["close_stuck"], "close_stuck"):
        item = _exact(item, ("parent", "entries"), "a close")
        _task(item["parent"], "parent")
        entries = [_exact(e, ("criterion", "check", "how", "changed_behaviour"), "a close entry")
                   for e in _list(item["entries"], "entries")]
        if not entries or not all(
            isinstance(e["criterion"], str) and _AC_RE.fullmatch(e["criterion"]) and isinstance(e["check"], str)
            and isinstance(e["how"], str) and isinstance(e["changed_behaviour"], bool) for e in entries
        ):
            raise _bad("a close needs entries of criterion, check, how and changed_behaviour")
        sw.require_utf8_text(entries)
        pending_check._refuse_structural_text(entries)
        closes.append(item)
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    return Proposal(
        spec, snap, _text(raw["title"], "title", 120), _text(raw["claim"], "claim", MAX_REASON_CHARS), states,
        criteria, covers, partial, folds, fold_reason, moves, asides, closes, digest,
    )


# --- calling the writers --------------------------------------------------------


def _script(what: str, main: Callable, argv: list[str], **kwargs) -> str:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = main(argv, **kwargs)
    if rc == 0:
        return out.getvalue()
    codes = re.findall(r"reason-code: ([A-Za-z0-9-]+)", out.getvalue() + err.getvalue())
    raise Refusal(f"{what} refused the write", codes[-1] if codes else "write-refused", 1 if rc == 1 else 2)


def _revision(ctx, record_id: str) -> str | None:
    try:
        return sw.read_record(ctx.runner, ctx.vault, record_id, "record-not-found", personal_only=False)[2]
    except Refusal:
        return None


def _revisions(ctx, record_ids: list[str]) -> dict[str, str]:
    found = {r: _revision(ctx, r) for r in record_ids}
    return {r: rev for r, rev in found.items() if rev is not None}


# --- the intent log -------------------------------------------------------------


class IntentLog:
    def __init__(self, path: Path):
        self.path = path
        self.events: list[dict] = []
        if not path.exists():
            return
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                event = json.loads(line)
                ok = (
                    isinstance(event, dict) and event.get("event") in ("intent", "done")
                    and isinstance(event.get("key"), str) and isinstance(event.get("write"), str)
                    and isinstance(event.get("records"), dict)
                )
                if not ok:
                    raise ValueError
                self.events.append(event)
        except (OSError, ValueError):
            raise Refusal("the intent log is not readable", "intent-log-unreadable", 2)

    def _append(self, event: str, key: str, write: str, records: dict[str, str]) -> None:
        line = json.dumps({"event": event, "key": key, "write": write, "records": records}, sort_keys=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (line + "\n").encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        self.events.append(json.loads(line))

    def intent(self, key: str, write: str, records: dict[str, str]) -> None:
        self._append("intent", key, write, records)

    def done(self, key: str, write: str, records: dict[str, str]) -> None:
        self._append("done", key, write, records)

    def revisions_after(self, record_id: str) -> set[str]:
        return {e["records"][record_id] for e in self.events if e["event"] == "done" and record_id in e["records"]}

    def dangling(self) -> list[dict]:
        finished = {e["key"] for e in self.events if e["event"] == "done"}
        return [e for e in self.events if e["event"] == "intent" and e["key"] not in finished]


# --- the writes -----------------------------------------------------------------


@dataclass
class Write:
    key: str
    kind: str
    target: str
    detail: Callable[[], str]
    records: Callable[[], list[str]]
    apply: Callable[[], None]
    pending: Callable[[], bool] | None = None
    landed: Callable[[], bool] | None = None

    def line(self) -> str:
        flat = "".join(" " if ch in _LINE_BREAKS else ch for ch in f"{self.kind} | {self.target} | {self.detail()}")
        return safe(flat)


class Ctx:
    def __init__(self, runner, name: str, vault: str, proposal: Proposal, run_dir: Path, run: str | None,
                 repo: str | None = None):
        self.runner, self.name, self.vault, self.p = runner, name, vault, proposal
        self.dir, self.run, self.repo = run_dir, run, repo
        self.spec_id = f"spec/{name}"
        self.parent: str | None = None
        self.ledger_names: list[str] = []

    def read(self) -> sp.SpecRead:
        return sp.read_spec(self.runner, self.name, self.vault)

    def entries(self) -> dict[str, followups.Entry]:
        return {e.id: e for e in followups.parse_followups(self.read().body)}

    def waiting_keys(self) -> dict:
        return sw.spec_entries(self.read().body)


def _ledger(ctx: Ctx):
    read = ctx.read()
    state = sp.gather_state(
        ctx.runner, read, {"all": [], "adopt": None, "stuck": [], "blocking": []}
    )
    return read, state


def _ledger_pending(ctx: Ctx) -> bool:
    read, state = _ledger(ctx)
    if state.reconciled == read.body:
        return False
    try:
        existing = {e.task_id: e for e in candidate_set.parse_ledger_entries(read.body)}
    except ValueError:
        existing = {}
    ctx.ledger_names = [
        f"task/{p.name}" for p in state.parents
        if p.name not in existing or (not existing[p.name].covers and not existing[p.name].partial
                                      and (p.covers or p.partial))
    ]
    return True


def _apply_ledger(ctx: Ctx) -> None:
    read, state = _ledger(ctx)
    if state.reconciled == read.body:
        return
    done = sw.write_record(ctx.runner, sw.update_argv(ctx.spec_id, ctx.vault, read.revision), state.reconciled)
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        if ctx.read().body == state.reconciled:
            return
        if sw.revision_changed(ctx.runner, ctx.vault, ctx.spec_id, read.revision, "spec-not-found"):
            raise Refusal(f"{ctx.spec_id} changed after it was read", "stale-spec", 2)
        raise Refusal(f"lore could not write {ctx.spec_id}", "spec-write-failed", 2)


def _write_file(ctx: Ctx, name: str, doc) -> str:
    path = ctx.dir / name
    sp.write_json_atomically(str(path), doc)
    return str(path)


def _apply_close(ctx: Ctx, item: dict) -> None:
    parent = _task(item["parent"], "parent")
    entries = _write_file(ctx, f"close-{parent}.json", item["entries"])
    _script("pending_check.py", pending_check.main,
            ["--spec", ctx.name, "--parent", parent, "--entries", entries, "--vault", ctx.vault], runner=ctx.runner)


def _apply_move(ctx: Ctx, doc: dict) -> None:
    _script("found_work.py", found_work.main, ["entry", "--session", "slice", "--vault", ctx.vault],
            stdin=json.dumps(doc), runner=ctx.runner)


def _apply_set_aside(ctx: Ctx) -> None:
    entries = _write_file(ctx, "set-asides.json", ctx.p.set_asides)
    _script("set_aside.py", set_aside.main, ["--spec", ctx.name, "--entries", entries, "--vault", ctx.vault],
            runner=ctx.runner)


def _loop_label(ctx: Ctx) -> str | None:
    value = gather._labels(ctx.read().sidecar).get(LOOP_LABEL)
    return value if isinstance(value, str) else None


def _apply_clear_label(ctx: Ctx) -> None:
    argv = ["record", "update", ctx.spec_id, "--vault", ctx.vault, "--unset-label", LOOP_LABEL]
    done = sw.write_record(ctx.runner, argv, None)
    if done is None or done.returncode != 0:
        raise Refusal(f"lore could not clear the loop label of {ctx.spec_id}", "spec-write-failed", 2)


def parent_body(p: Proposal) -> str:
    parts = [f"**Value claim:** {p.claim}"]
    if p.covers:
        parts.append(f"**Covers:** {', '.join(p.covers)}")
    if p.partial:
        parts.append(f"**Partially covers:** {', '.join(p.partial)}")
    if p.folds:
        parts.append("**Folds:** " + ", ".join(f"spec/{p.spec}#{f}" for f in p.folds))
    body = "\n\n".join(parts) + "\n"
    if p.states:
        body += f"\n## Enumerated states\n\n{p.states}\n"
    return body


def _build_member(ctx: Ctx) -> str | None:
    """The workspace member the parent's build belongs in: the one listed member the spec's `## Maturity` stamp
    names, by the rule plan uses to pick its target repository; None outside a workspace root or when the stamp
    names none or several."""
    members = plan_prepare.workspace_members(ctx.repo)
    named = [m for m in plan_prepare._stamped(ctx.read().body) if m in members and SAFE_MEMBER.fullmatch(m)]
    return named[0] if len(named) == 1 else None


def _apply_create(ctx: Ctx) -> None:
    argv = [
        "record", "create", "--kind", "task", f"--title={ctx.p.title}", "--status", "in-progress", "--vault", ctx.vault,
        "--related", f"spec={ctx.name}", "--label", gather.SLICE_LABEL, "--label", f"{sp.RUN_LABEL}={ctx.run}",
    ]
    member = _build_member(ctx)
    if member is not None:
        argv += ["--label", f"{MEMBER_LABEL}={member}"]
    done = sw.write_record(ctx.runner, argv, parent_body(ctx.p))
    first = done.stdout.splitlines()[0].strip() if done is not None and done.returncode == 0 and done.stdout else ""
    match = _TASK_RE.fullmatch(first)
    if match is None or not gather._shape_ok(match.group(1)):
        raise Refusal("lore could not create the slice parent", "create-failed", 2)
    ctx.parent = match.group(1)


def _apply_fold(ctx: Ctx) -> None:
    doc = {
        "transition": "fold", "parent": f"task/{ctx.parent}", "spec": ctx.spec_id, "entries": ctx.p.folds,
        "reason": ctx.p.fold_reason,
    }
    _apply_move(ctx, doc)


def _entries_state(ctx: Ctx, ids: list[str], test: Callable[[followups.Entry], bool]) -> bool:
    try:
        entries = ctx.entries()
    except (followups.FollowupsError, covers_gate.DuplicateHeadingError, Refusal):
        return False
    return all(i in entries and test(entries[i]) for i in ids)


def _move_landed(ctx: Ctx, doc: dict, test: Callable[[followups.Entry], bool] | None) -> Callable[[], bool] | None:
    if doc["transition"] == "restore":
        def restored() -> bool:
            try:
                by_id = ctx.entries()
            except (followups.FollowupsError, covers_gate.DuplicateHeadingError, Refusal):
                return False
            return all(
                i in by_id and any(e.status_kind == "open" and found_work._is_restored_copy(e, by_id[i])
                                   for e in by_id.values())
                for i in doc["entries"])
        return restored
    if test is None:
        return None
    return lambda: _entries_state(ctx, doc["entries"], test)


def _move_detail(doc: dict) -> str:
    detail = f"{', '.join(doc['entries'])} for {doc['parent']}: {doc['reason']}"
    answer = doc.get("operator_answer")
    if answer is None:
        return detail
    quoted = " ".join(answer.split())
    return f"{detail} (held entry, security or operator-owned, moved on the operator's recorded answer: \"{quoted}\")"


def build_writes(ctx: Ctx) -> list[Write]:
    p, writes = ctx.p, []
    spec_id = ctx.spec_id
    for item in p.closes:
        parent = _task(item["parent"], "parent")
        criteria = [e["criterion"] for e in item["entries"]]
        writes.append(Write(
            f"{p.digest}:close-stuck:{parent}", "close-stuck", f"task/{parent}",
            lambda c=criteria: f"{', '.join(c)} move to pending checks on the spec's waiting list",
            lambda parent=parent: [spec_id, f"task/{parent}"], lambda item=item: _apply_close(ctx, item),
            landed=lambda parent=parent, criteria=criteria: all(
                (c, parent) in ctx.waiting_keys() and ctx.waiting_keys()[(c, parent)].status == "waiting"
                for c in criteria),
        ))
    writes.append(Write(
        f"{p.digest}:ledger-reconcile", "ledger-reconcile", spec_id,
        lambda: "ledger lines added or extended for " + (", ".join(ctx.ledger_names) or "done slices"),
        lambda: [spec_id], lambda: _apply_ledger(ctx), pending=lambda: _ledger_pending(ctx),
        landed=lambda: not _ledger_pending(ctx),
    ))
    for i, doc in enumerate(p.moves):
        kind = doc["transition"]
        test = {
            "drop": lambda e: e.status_kind == "dropped",
            "keep": lambda e: e.governing_verdict is not None and e.governing_verdict[0] == "kept by operator",
        }.get(kind)
        writes.append(Write(
            f"{p.digest}:entry-{kind}:{i}", f"entry-{kind}", spec_id,
            lambda doc=doc: _move_detail(doc),
            lambda: [spec_id], lambda doc=doc: _apply_move(ctx, doc),
            landed=_move_landed(ctx, doc, test),
        ))
    if p.set_asides:
        criteria = [a["criterion"] for a in p.set_asides]
        writes.append(Write(
            f"{p.digest}:set-aside", "set-aside", spec_id,
            lambda: "; ".join(f"{a['criterion']} waits on: {a['waits_on']}" for a in p.set_asides),
            lambda: [spec_id], lambda: _apply_set_aside(ctx),
            landed=lambda: all(
                any(
                    k[0] == c and e.kind == "set aside" and e.status == "waiting"
                    for k, e in ctx.waiting_keys().items()
                )
                for c in criteria),
        ))
    writes.append(Write(
        f"{p.digest}:clear-loop-label", "clear-loop-label", spec_id,
        lambda: f"{LOOP_LABEL}={_loop_label(ctx)} comes off, so the loop is selecting again",
        lambda: [spec_id], lambda: _apply_clear_label(ctx), pending=lambda: _loop_label(ctx) is not None,
    ))
    writes.append(Write(
        f"{p.digest}:create-parent", "create-parent", "task/<new>",
        lambda: f"{p.title}; covers {', '.join(p.covers) or 'none'}; partly covers {', '.join(p.partial) or 'none'}",
        lambda: [f"task/{ctx.parent}"] if ctx.parent else [], lambda: _apply_create(ctx),
        pending=lambda: ctx.parent is None,
    ))
    if p.folds:
        writes.append(Write(
            f"{p.digest}:fold-entries", "fold-entries", spec_id,
            lambda: f"{', '.join(p.folds)} into the new slice parent",
            lambda: [spec_id], lambda: _apply_fold(ctx),
            landed=lambda: ctx.parent is not None and _entries_state(
                ctx, p.folds, lambda e: e.status_kind == "folded" and e.status_detail == f"task/{ctx.parent}"),
        ))
    return writes


# --- validation and the stale check ---------------------------------------------


def _certify(body: str, covers: list[str], partial: list[str], folds: list[str]) -> None:
    argv: list[str] = []
    if covers:
        argv += ["--covers", ", ".join(covers)]
    if partial:
        argv += ["--partial-covers", ", ".join(partial)]
    if folds:
        argv += ["--folds", ", ".join(folds)]
    if not argv:
        return
    saved = sys.stdin
    sys.stdin = io.TextIOWrapper(io.BytesIO(body.encode("utf-8")), encoding="utf-8")
    captured = io.StringIO()
    try:
        with contextlib.redirect_stderr(captured):
            rc = covers_gate.main(argv)
    finally:
        sys.stdin = saved
    if rc == 0:
        return
    text = captured.getvalue()
    codes = re.findall(r"reason-code: (\S+)", text)
    code = codes[-1] if codes else ("fold-not-open" if "--folds" in text else "covers-refused")
    raise Refusal("covers_gate refused the proposed lists", code, 1 if rc == 1 else 2)


def validate_criteria(ctx: Ctx, read: sp.SpecRead) -> None:
    p = ctx.p
    wanted = set(p.covers) | set(p.partial)
    if set(p.criteria) != wanted:
        raise Refusal(
            "the quoted criteria must be exactly those the slice covers or partly covers", "criteria-not-quoted", 1
        )
    try:
        words = checklist_gather._criteria(read.body)
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 2)
    missing = [c for c in sorted(wanted) if words.get(c) is None]
    if missing:
        raise Refusal(f"the spec holds no criterion {', '.join(missing)}", "criterion-not-found", 1)
    for cid, text in p.criteria.items():
        if text != checklist_gather._clean(words[cid]):
            raise Refusal(f"{cid} is quoted differently from the spec's own words", "criterion-quoted-differently", 1)
    overlap = sorted(wanted & {a["criterion"] for a in p.set_asides})
    if overlap:
        raise Refusal(f"{', '.join(overlap)} is both set aside and covered", "set-aside-also-covered", 1)


def validate_closes(ctx: Ctx) -> None:
    for item in ctx.p.closes:
        parent = _task(item["parent"], "parent")
        rc, stuck, _ = sp.stuck_criteria(ctx.runner, ctx.name, parent, ctx.vault)
        if rc != 0 or not {e["criterion"] for e in item["entries"]} <= set(stuck or []):
            raise Refusal(f"task/{parent} is not stuck on those manual checks alone", "close-not-stuck", 1)


def validate_gates(ctx: Ctx, read: sp.SpecRead) -> None:
    kept = {e for m in ctx.p.moves if m["transition"] == "keep" for e in m["entries"]}
    _certify(read.body, ctx.p.covers, ctx.p.partial, [f for f in ctx.p.folds if f not in kept])


def validate_adopted(ctx: Ctx, body: str) -> None:
    p = ctx.p
    same = (
        sp._field(body, "Value claim") == p.claim
        and (sp._field(body, "Covers") or "") == ", ".join(p.covers)
        and (sp._field(body, "Partially covers") or "") == ", ".join(p.partial)
    )
    if not same:
        raise Refusal("the slice this run already created differs from the proposal", "adopted-parent-differs", 1)


def stale_changes(ctx: Ctx, read: sp.SpecRead, open_names: list[str], log: IntentLog) -> list[str]:
    snap, changes = ctx.p.snapshot, []
    if read.revision not in {snap["spec_revision"], *log.revisions_after(ctx.spec_id)}:
        changes.append("spec content: the spec changed after the proposal was made")
    expected = set(snap["open_slice_parents"]) | ({ctx.parent} if ctx.parent else set())
    current = set(open_names)
    changes += [f"slice opened: task/{n}" for n in sorted(current - expected)]
    changes += [f"slice closed: task/{n}" for n in sorted(expected - current)]
    return changes


# --- commands -------------------------------------------------------------------


@dataclass
class Outcome:
    name: str
    lines: list[str]


_DETAILED = frozenset({"invalid-proposal"})


def _refused(r: Refusal) -> Outcome:
    lines = [f"reason-code: {r.reason_code}", f"remedy: {REMEDIES.get(r.reason_code, _DEFAULT_REMEDY)}"]
    if r.reason_code in _DETAILED:
        lines.append(f"detail: {r}")
    return Outcome("refused", lines)


class _Wrote(Exception):
    """A write began, so a refusal after it is a failure, not a clean refusal."""


def _open_parents(ctx: Ctx):
    found = sp.slice_parents(ctx.runner, ctx.vault, ctx.name, sp.OPEN_STATUS_QUERY, sp.OPEN_STATUSES)
    adopted = next(
        (n for n, side, body in found if ctx.run and gather._labels(side).get(sp.RUN_LABEL) == ctx.run), None
    )
    bodies = {n: body for n, _, body in found}
    return [n for n, _, _ in found], adopted, bodies


def _prepare(args, runner, require_run: bool):
    name = sp.bare_spec(args.spec)
    sw.check_names(args.vault)
    if require_run and args.run is None:
        raise Refusal("--run is required", "invalid-arguments", 2)
    if args.run is not None and not events.RUNID_RE.fullmatch(args.run):
        raise Refusal("--run must be a run id", "invalid-arguments", 2)
    run_dir = Path(args.dir)
    if not run_dir.is_dir():
        raise Refusal("--dir must be an existing directory", "invalid-arguments", 2)
    proposal = load_proposal(args.proposal, read_recorded_answers(args.answer_file, args.answer_sha))
    if proposal.spec != name:
        raise _bad("the proposal is for another spec")
    read = sp.read_spec(runner, name, args.vault)
    ctx = Ctx(runner, name, read.vault, proposal, run_dir, args.run, getattr(args, "repo", None))
    return ctx, read


def _settle(ctx: Ctx, read: sp.SpecRead, writes: list[Write], log: IntentLog):
    """Adopt this run's parent, close the intents a kill left open, and decide stale. Returns (the stale
    changes, the adopted parent's body or None)."""
    names, adopted, bodies = _open_parents(ctx)
    ctx.parent = adopted
    by_key = {w.key: w for w in writes}
    for event in log.dangling():
        write = by_key.get(event["key"])
        if write is not None and write.landed is not None and write.landed():
            log.done(write.key, write.kind, _revisions(ctx, write.records()))
    fresh = ctx.read()
    return stale_changes(ctx, fresh, names, log), bodies.get(adopted) if adopted else None


def _stale(changes: list[str]) -> Outcome:
    return Outcome("stale", [f"changed: {c}" for c in changes] + ["remedy: propose again from the spec as it is now"])


def plan_or_create(args, runner, apply: bool) -> Outcome:
    ctx, read = _prepare(args, runner, require_run=apply)
    log = IntentLog(ctx.dir / INTENT_FILE)
    writes = build_writes(ctx)
    changes, adopted_body = _settle(ctx, read, writes, log)
    if changes:
        return _stale(changes)
    read = ctx.read()
    validate_criteria(ctx, read)
    validate_closes(ctx)
    if adopted_body is not None:
        validate_adopted(ctx, adopted_body)
    else:
        validate_gates(ctx, read)
    todo = [w for w in writes if w.pending is None or w.pending()]
    if not apply:
        return Outcome("plan", [f"write: {w.line()}" for w in todo])
    made = []
    adopted = ctx.parent is not None
    try:
        for w in todo:
            if w.pending is not None and not w.pending():
                continue
            log.intent(w.key, w.kind, _revisions(ctx, w.records()))
            made.append(w)
            w.apply()
            log.done(w.key, w.kind, _revisions(ctx, w.records()))
    except Refusal as r:
        r.landed = len(made) - 1
        raise _Wrote(r)
    return Outcome("adopted" if adopted else "created",
                   [f"parent: task/{ctx.parent}"] + [f"write: {w.line()}" for w in made])


def finish_command(args, runner, forge=None, clock=None) -> Outcome:
    name = sp.bare_spec(args.spec)
    sw.check_names(args.vault)
    reason = None
    if args.result == "stopped":
        if args.reason_file is None:
            raise Refusal("a stopped loop needs its reason in --reason-file", "reason-required", 1)
        try:
            reason = Path(args.reason_file).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            raise Refusal("--reason-file could not be read as UTF-8 text", "reason-required", 1)
        if not reason or len(reason) > MAX_REASON_CHARS:
            raise Refusal("the reason must be one non-empty line of at most 500 characters", "reason-required", 1)
        _text(reason, "reason", MAX_REASON_CHARS)
    read = sp.read_spec(runner, name, args.vault)
    lines: list[str] = []
    if args.result == "complete":
        with tempfile.TemporaryDirectory() as tmp:
            try:
                certify = argparse.Namespace(spec=name, run=None, repo=args.repo, vault=read.vault, after_check=True)
                state = prep._decide(runner, certify, Path(tmp), forge=forge, clock=clock)
            except prep._Outcome as stop:
                state = stop
        if state.name != "complete":
            raise Refusal("the spec cannot be certified complete", "not-complete", 1)
        if "ended: already-complete" not in state.lines:
            if _label(runner, read, "complete"):
                lines.append(f"write: {safe(f'loop-label | spec/{name} | {LOOP_LABEL}=complete')}")
    elif args.result == "stopped":
        if _label(runner, read, "stopped"):
            lines.append(f"write: {safe(f'loop-label | spec/{name} | {LOOP_LABEL}=stopped')}")
        note = f"The slice loop stopped early: {reason}"
        fresh = sp.read_spec(runner, name, read.vault)
        if note not in fresh.body:
            sw.place_section(runner, read.vault, name, f"## {NOTES_SECTION}", note, fresh.revision,
                             amend_reason=reason)
            lines.append(f"write: {safe(f'stop-note | spec/{name} | {note}')}")
    return Outcome("finished", [f"result: {args.result}", *lines])


def _label(runner, read: sp.SpecRead, value: str) -> bool:
    """Set the loop label; False when it already held `value` and nothing was written."""
    if gather._labels(read.sidecar).get(LOOP_LABEL) == value:
        return False
    argv = ["record", "update", f"spec/{read.name}", "--vault", read.vault, "--label", f"{LOOP_LABEL}={value}"]
    done = sw.write_record(runner, argv, None)
    if done is None or done.returncode != 0:
        raise Refusal(f"lore could not set the loop label of spec/{read.name}", "spec-write-failed", 2)
    return True


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in ("plan", "create"):
        p = sub.add_parser(name)
        p.add_argument("--spec", required=True)
        p.add_argument("--proposal", required=True)
        p.add_argument("--dir", required=True)
        p.add_argument("--run")
        p.add_argument("--answer-file", action="append", default=[])
        p.add_argument("--answer-sha", action="append", default=[])
        p.add_argument("--vault")
    sub.choices["create"].add_argument("--repo")
    f = sub.add_parser("finish")
    f.add_argument("--spec", required=True)
    f.add_argument("--result", required=True, choices=("complete", "waiting", "stopped"))
    f.add_argument("--reason-file")
    f.add_argument("--repo", default=".")
    f.add_argument("--vault")
    return ap.parse_args(argv)


def main(argv: list[str], runner=None, forge=None, clock=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        try:
            if args.command == "finish":
                outcome = finish_command(args, runner, forge, clock)
            else:
                outcome = plan_or_create(args, runner, apply=args.command == "create")
        except Refusal as r:
            if r.reason_code in ("invalid-arguments", "intent-log-unreadable", "unsafe-output"):
                raise
            outcome = _refused(r)
    except _Wrote as wrote:
        r = wrote.args[0]
        print(f"{PROG}: written: {r.landed + 1 if r.landed >= 0 else 0} write(s) landed before this refusal; "
              "a re-run resumes", file=sys.stderr)
        emit_refusal(PROG, r)
        return 2
    except Refusal as r:
        emit_refusal(PROG, r)
        return 2
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome.name}")
    for line in outcome.lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
