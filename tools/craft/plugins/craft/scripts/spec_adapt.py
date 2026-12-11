#!/usr/bin/env python3
"""Spec adapt: reads the spec amends an in-flight slice parent has not yet adapted to, through lore only. Nothing
it does writes a record.

    spec_adapt.py read --spec S --parent P --entries 3,5 [--vault V]

`S` is a bare spec name or `spec/<name>`, `P` a bare slice-parent name or `task/<name>`. Every record name is
checked against the safe-name shape before it reaches a lore command; a name that fails stops the script with
`invalid-name`.

`--entries` names change-history entries by number. A number is the entry's 1-based position in the spec's
`change-history`, oldest first (the numbering `lore record history --body-before N` uses). Only the named entries
are returned as facts, in number order, each counted once; an empty list returns none. The output is one JSON
object:

    spec, parent   the bare names
    entries        one object per named entry: `number`, `initiated-by`, `removed` (ids that left the spec's
                   declared criteria), `removed-words` ({id: its old words}), `reworded` ([{id, before, after}]
                   for an id whose words changed; when only the `Verified by` trailer changed, before and after
                   keep it), `added` (ids that were not in the body before)
    not-adapted    the numbers alone of every other entry made at or after the parent's creation that the
                   parent's adapted set (label `craft/adapted-entries`, a comma list of positive integers) does
                   not hold. Nothing acts on them; the comparison is `at >= created-at`, so a same-second entry
                   made just before the parent is over-listed, never missed.

The facts of an entry come from the body before it and the body after it (`lore record history --body-before N`
and `N+1`, the current body for the last entry), compared by criterion id. When lore refuses `--body-before`, the
entry's own diff is read instead: its `-` and `+` criterion lines, one line each.

Refusals (exit 1 for a violation of the contract, 2 when the read could not be made): `bad-entry` (2),
`entry-not-found`, `already-adapted`, `spec-not-ready` (the spec is neither ready nor planned), `not-a-slice-parent`,
`adapted-entries-unreadable` (2), `malformed-change-history` (2), `lore-failed` / `lore-missing` / `lore-timeout`
(2), `invalid-name` (2). A refusal prints `spec_adapt.py: reason: ...` and `spec_adapt.py: reason-code: ...` on
stderr and prints no facts.

    spec_adapt.py plan --spec S --parent P --entries 3,5 [--vault V] [--run-dir DIR]

`plan` reads the same entries and prints what they call for on the parent, as JSON: `covers-edit` (null, or the
`covers` and `partial` lists after the edit and the `dropped` ids: every covered or partly covered id that left
the spec; a reworded id stays and nothing is ever added), `observation-lines-to-drop`, `unbuilt` (children in
status open or ready that the parent's `craft/handed-out` mark does not name), `built` (every other child),
`nothing-left` (every covered id left the spec: the plan reports it and empties nothing), `needs-worker`,
`not-adapted` and `inputs-file`. With `--run-dir` and `needs-worker`, it writes `adapt-inputs.json` (mode 0600,
credential-scrubbed) there: `spec`, `parent`, `entries` (number, removed, reworded, added), `criteria`
(`before` and `after`, id to words) and `tasks` (name and body as stored, unbuilt tasks only). A mark that cannot be
read refuses `unreadable-mark` (exit 1) and a parent whose coverage lines cannot be read `unreadable-parent`;
nothing is planned or written.

    spec_adapt.py apply --spec S --parent P --entries 3,5 [--revision FILE] [--run-dir DIR ...] --log-dir DIR
                        [--vault V]

`apply` writes the adaptation (see `apply_adaptation`). `--log-dir` is required and names the folder the intent
log lives in: a folder other than the one holding `--revision` and not below it (`log-dir-missing`,
`log-dir-unsafe`).

This module is also the library the plan and build rituals use: `read_adaptation`, `parse_adapted_entries`,
`plan_adaptation`, `write_adapt_inputs` and `entries_text`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_gather  # noqa: E402
import covers_gate  # noqa: E402
import followup_dispose  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import handed_out  # noqa: E402
import markdown_section  # noqa: E402
import parent_coverage  # noqa: E402
import plan_apply  # noqa: E402
import plan_shape  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe, safe_keeping_paths  # noqa: E402
from observation_gate import _ends_inside_masked_region  # noqa: E402
from slice_create import IntentLog  # noqa: E402

PROG = "spec_adapt.py"
ADAPTED_LABEL = "craft/adapted-entries"
_NUMBER_RE = re.compile(r"[1-9][0-9]{0,8}")
_DIFF_CRITERION_RE = re.compile(r"^([-+])(- \*\*AC\d+\.\*\*.*)$")
_ID_RE = re.compile(r"^- \*\*(AC\d+)\.\*\*")
INPUTS_FILE = "adapt-inputs.json"
REVISION_FILE = "adapt-revision.json"
ADAPTED_PLAN_FILE = "adapted-plan.json"
ADAPTED_CRITERIA_FILE = plan_write.ADAPTED_CRITERIA_FILE
INTENT_FILE = "adapt-intent.jsonl"
ADAPTABLE_SPEC_STATUSES = ("ready", "planned")
UNBUILT_STATUSES = ("open", "ready")
ACTIONS = ("keep", "revise", "drop")
REVISION_FIELDS = ("delivers", "test_contract", "files")
EXPLANATION_MAX = 500
RESULT_FILE = "write-result.json"
BASE_FILE = plan_write.BASE_FILE


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


# --- numbers -------------------------------------------------------------------


def parse_entry_numbers(text: str) -> list[int]:
    """The entry numbers of a comma list; an empty text is no entries. Any token that is not a positive integer
    refuses `bad-entry`."""
    if not text.strip():
        return []
    tokens = [t.strip() for t in text.split(",")]
    if not all(_NUMBER_RE.fullmatch(t) for t in tokens):
        raise Refusal("--entries must be positive integers separated by commas", "bad-entry", 2)
    return [int(t) for t in tokens]


def parse_adapted_entries(value: str) -> list[int]:
    """The sorted numbers a parent's `craft/adapted-entries` label holds. A value that is not a comma list of
    positive integers (an empty one included) refuses `adapted-entries-unreadable`: it is never read as empty."""
    if not isinstance(value, str) or not all(_NUMBER_RE.fullmatch(t) for t in value.split(",")):
        raise Refusal(
            f"the {ADAPTED_LABEL} label is not a comma list of positive integers", "adapted-entries-unreadable", 2
        )
    return sorted({int(t) for t in value.split(",")})


def _adapted_label(sidecar: dict) -> tuple[str | None, list[int]]:
    """(the raw `craft/adapted-entries` label of a parent's sidecar or None, the numbers it holds). A label that is
    present and unreadable refuses `adapted-entries-unreadable`."""
    label = gather._labels(sidecar).get(ADAPTED_LABEL)
    return label, parse_adapted_entries(label) if label is not None else []


def entries_text(numbers: list[int]) -> str:
    """`entry 3` or `entries 3, 5`: change-history entry numbers as the adapt's sentences name them."""
    return f"{'entry' if len(numbers) == 1 else 'entries'} {', '.join(map(str, numbers))}"


def _checked_numbers(numbers) -> list[int]:
    for n in numbers:
        if type(n) is not int or n < 1:
            raise Refusal("an entry number must be a positive integer", "bad-entry", 2)
    return sorted(set(numbers))


# --- reading lore ---------------------------------------------------------------


def _lore(runner, argv: list[str]):
    try:
        return gather._call(runner, argv)
    except gather.GatherError as err:
        raise sw.refusal_from(err)


def _history(sidecar: dict) -> list[dict]:
    history = sidecar.get("change-history", [])
    if not isinstance(history, list):
        raise Refusal("the spec's change history is not a list", "malformed-change-history", 2)
    for entry in history:
        if not isinstance(entry, dict) or not isinstance(entry.get("at"), str):
            raise Refusal("a change-history entry is not readable", "malformed-change-history", 2)
    return history


def _flat(text: str) -> str:
    return checklist_gather._CRITERION_PREFIX_RE.sub("", " ".join(text.split()), count=1).strip()


def _criterion_map(body: str) -> dict[str, str]:
    try:
        return {cid: _flat(text) for cid, text in checklist_gather._criterion_texts(body).items()}
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 2)


def _diff_maps(diff: str) -> tuple[dict[str, str], dict[str, str]]:
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    for line in str(diff).splitlines():
        match = _DIFF_CRITERION_RE.match(line)
        if match is None:
            continue
        sign, text = match.groups()
        target = before if sign == "-" else after
        target[_ID_RE.match(text).group(1)] = _flat(text)
    return before, after


def _words(text: str) -> str:
    return checklist_gather._words(text)


def _clean(text: str) -> str:
    return checklist_gather._clean(text)


def _diff_facts(before: dict[str, str], after: dict[str, str]) -> dict:
    removed = sorted(set(before) - set(after), key=_id_order)
    reworded = []
    for cid in sorted(set(before) & set(after), key=_id_order):
        if before[cid] == after[cid]:
            continue
        old, new = _words(before[cid]), _words(after[cid])
        if old == new:
            old, new = before[cid], after[cid]
        reworded.append({"id": cid, "before": _clean(old), "after": _clean(new)})
    return {
        "removed": removed,
        "removed-words": {cid: _clean(_words(before[cid])) for cid in removed if cid in before},
        "reworded": reworded,
        "added": sorted(set(after) - set(before), key=_id_order),
    }


def _id_order(cid: str) -> int:
    return int(cid[2:])


def _body_before(runner, vault: str, spec: str, number: int, layer: str) -> str | None:
    done = _lore(runner, ["record", "history", f"spec/{spec}", "--vault", vault, "--body-before", str(number)])
    if done.returncode != 0:
        return None
    return checklist_gather._unescape(done.stdout) if layer == "shared" else done.stdout


def _entry_facts(runner, read: sp.SpecRead, layer: str, history: list[dict], number: int) -> dict:
    entry = history[number - 1]
    before_body = _body_before(runner, read.vault, read.name, number, layer)
    if number == len(history):
        after_body = read.body if before_body is not None else None
    else:
        after_body = _body_before(runner, read.vault, read.name, number + 1, layer) if before_body is not None else None
    if before_body is not None and after_body is not None:
        before, after = _criterion_map(before_body), _criterion_map(after_body)
    else:
        before, after = _diff_maps(entry.get("diff", ""))
    initiated = entry.get("initiated-by")
    return {
        "number": number,
        "initiated-by": initiated if isinstance(initiated, str) else None,
        **_diff_facts(before, after),
    }


# --- the read -------------------------------------------------------------------


def _read_parent(runner, read: sp.SpecRead, parent: str) -> dict:
    sidecar = sw.read_record(runner, read.vault, f"task/{parent}", "parent-not-found", personal_only=False)[0]
    if not parent_coverage.is_slice_parent(sidecar, read.name, sp.OPEN_STATUSES):
        raise Refusal("the task is not an open slice parent related to this spec", "not-a-slice-parent", 1)
    return sidecar


def read_adaptation(runner, spec: str, parent: str, numbers, vault: str | None = None) -> dict:
    """The facts of exactly the entries `numbers` names, and the numbers alone of the other entries the parent
    has not adapted to. Reads only; every failure is a `Refusal`."""
    return _read_adaptation(runner, spec, parent, numbers, vault)[0]


def _read_adaptation(runner, spec: str, parent: str, numbers, vault: str | None) -> tuple[dict, sp.SpecRead]:
    spec_name = sp.bare_spec(spec)
    parent_name = parent.removeprefix("task/")
    sw.check_names(parent_name)
    wanted = _checked_numbers(numbers)
    read = sp.read_spec(runner, spec_name, vault)
    if read.sidecar.get("status") not in ADAPTABLE_SPEC_STATUSES:
        raise Refusal("the spec is neither ready nor planned", "spec-not-ready", 1)
    parent_sidecar = _read_parent(runner, read, parent_name)
    adapted = _adapted_label(parent_sidecar)[1]
    baseline = parent_sidecar.get("created-at")
    if not isinstance(baseline, str):
        raise Refusal("the parent's creation time is not readable", "malformed-sidecar", 2)
    history = _history(read.sidecar)
    missing = [n for n in wanted if n > len(history)]
    if missing:
        raise Refusal(f"the spec's change history holds no entry {', '.join(map(str, missing))}", "entry-not-found", 1)
    held = [n for n in wanted if n in adapted]
    if held:
        raise Refusal(f"the parent has already adapted to entry {', '.join(map(str, held))}", "already-adapted", 1)
    layer = _layer(runner, read)
    doc = {
        "spec": read.name,
        "parent": parent_name,
        "entries": [_entry_facts(runner, read, layer, history, n) for n in wanted],
        "not-adapted": [
            n
            for n, entry in enumerate(history, 1)
            if n not in wanted and n not in adapted and entry["at"] >= baseline
        ],
    }
    return doc, read


def _layer(runner, read: sp.SpecRead) -> str:
    return sw.read_record(runner, read.vault, f"spec/{read.name}", "spec-not-found", personal_only=False)[3]


# --- the plan -------------------------------------------------------------------


@dataclass(frozen=True)
class CoversEdit:
    """The parent's coverage lists after the edit (`covers`, `partial`) and the ids the edit drops from them."""

    covers: list[str]
    partial: list[str]
    dropped: list[str]


@dataclass(frozen=True)
class AdaptPlan:
    """What the named entries call for on one slice parent. Nothing here is written.

    `covers_edit` is None when no covered or partly covered id left the spec; it is never an id added. A slice
    whose every covered id left the spec has `nothing_left` set and its `covers_edit` lists empty: the plan does
    not empty a parent, and a caller refuses it. `unbuilt` is every child in status open or ready that the
    parent's craft/handed-out mark does not name; `built` is every other child. `revisions` holds the revision of
    the parent and of each unbuilt task as the plan read them: apply refuses `stale-parent` or `stale-task` when a
    record has moved on since, other than by the adapt's own logged writes. `touched` is every covered or
    partly covered id an entry removed or reworded. `needs_worker` is set when the
    entries removed or reworded a covered id and an unbuilt task exists. `inputs` is the spec-adapter's inputs
    document (None unless `needs_worker`), written only by `write_adapt_inputs`.
    """

    spec: str
    parent: str
    covers_edit: CoversEdit | None
    observation_lines_to_drop: list[str]
    unbuilt: list[str]
    built: list[str]
    nothing_left: bool
    needs_worker: bool
    not_adapted: list[int]
    inputs: dict | None
    criteria: dict | None = None
    touched: list[str] = field(default_factory=list)
    revisions: dict[str, str] = field(default_factory=dict)

    def as_json(self, inputs_file: str | None = None) -> dict:
        edit = self.covers_edit
        return {
            "spec": self.spec,
            "parent": self.parent,
            "covers-edit": None
            if edit is None
            else {"covers": edit.covers, "partial": edit.partial, "dropped": edit.dropped},
            "observation-lines-to-drop": self.observation_lines_to_drop,
            "unbuilt": self.unbuilt,
            "built": self.built,
            "nothing-left": self.nothing_left,
            "needs-worker": self.needs_worker,
            "not-adapted": self.not_adapted,
            "inputs-file": inputs_file,
        }


def _stored(runner, vault: str, name: str) -> plan_write.ParentRead:
    """A record as stored (body unescaped). Wraps plan_write's private `_read_in`, the one place this module
    reaches it, which plan_apply reads task bodies through as well."""
    return plan_write._read_in(runner, vault, name)


def _children(runner, vault: str, parent: str) -> list[tuple[str, str]]:
    """(name, status) of every task whose parent is `parent`, dropped ones included. Wraps found_work's private
    `_children_of`, the one place this module reaches it."""
    try:
        return found_work._children_of(runner, vault, parent)
    except found_work.Refusal as r:
        raise Refusal("the task list could not be read", r.reason_code, 2) from None


def _criteria_words(facts: dict, current: dict[str, str]) -> dict[str, dict[str, str]]:
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    for entry in facts["entries"]:
        for cid, words in entry["removed-words"].items():
            before.setdefault(cid, words)
            after.pop(cid, None)
        for change in entry["reworded"]:
            before.setdefault(change["id"], change["before"])
            after[change["id"]] = change["after"]
        for cid in entry["added"]:
            if cid in current:
                after[cid] = _clean(_words(current[cid]))
    return {"before": before, "after": after}


def plan_adaptation(runner, spec: str, parent: str, numbers, vault: str | None = None) -> AdaptPlan:
    """The covers edit, the observation lines to drop and the unbuilt task set the entries `numbers` name call
    for on `parent`. Reads only. Every failure is a `Refusal`, and a parent whose handed-out mark cannot be read
    refuses `unreadable-mark` before anything is planned, so no task is ever taken for unbuilt on a guess."""
    facts, read = _read_adaptation(runner, spec, parent, numbers, vault)
    name = facts["parent"]
    handed = set(handed_out.read_handed_out(runner, name))
    stored_parent = _stored(runner, read.vault, name)
    coverage = parent_coverage.ParentCoverage(stored_parent.body)
    held = [*coverage.covers, *coverage.partial]
    removed = {cid for entry in facts["entries"] for cid in entry["removed"]}
    reworded = {change["id"] for entry in facts["entries"] for change in entry["reworded"]}
    dropped = sorted(removed & set(held), key=_id_order)
    edit = None
    if dropped:
        edit = CoversEdit(
            covers=[c for c in coverage.covers if c not in dropped],
            partial=[c for c in coverage.partial if c not in dropped],
            dropped=dropped,
        )
    children = sorted(_children(runner, read.vault, name))
    unbuilt = [n for n, status in children if status in UNBUILT_STATUSES and n not in handed]
    built = [n for n, _ in children if n not in unbuilt]
    nothing_left = edit is not None and not edit.covers and not edit.partial
    needs_worker = bool((removed | reworded) & set(held)) and bool(unbuilt)
    criteria = _criteria_words(facts, _criterion_map(read.body))
    inputs = None
    if needs_worker:
        inputs = {
            "spec": facts["spec"],
            "parent": name,
            "entries": [
                {
                    "number": entry["number"],
                    "removed": entry["removed"],
                    "reworded": entry["reworded"],
                    "added": entry["added"],
                }
                for entry in facts["entries"]
            ],
            "criteria": criteria,
            "tasks": [{"name": n, "body": _stored(runner, read.vault, n).body} for n in unbuilt],
        }
    return AdaptPlan(
        spec=facts["spec"],
        parent=name,
        covers_edit=edit,
        observation_lines_to_drop=[c for c in dropped if c in coverage.obs_lines],
        unbuilt=unbuilt,
        built=built,
        nothing_left=nothing_left,
        needs_worker=needs_worker,
        not_adapted=facts["not-adapted"],
        inputs=inputs,
        criteria=criteria,
        touched=sorted((removed | reworded) & set(held), key=_id_order),
        revisions={
            f"task/{name}": stored_parent.revision,
            **{f"task/{n}": _read_task(runner, read.vault, n).revision for n in unbuilt},
        },
    )


def _scrubbed(value):
    if isinstance(value, str):
        return scrub_credential_shaped(value)
    if isinstance(value, list):
        return [_scrubbed(v) for v in value]
    if isinstance(value, dict):
        return {k: _scrubbed(v) for k, v in value.items()}
    return value


def write_adapt_inputs(result: AdaptPlan, run_dir) -> Path | None:
    """Write the spec-adapter's inputs file, `adapt-inputs.json` (mode 0600), into `run_dir` and return its path;
    None, and no file, when the plan calls for no worker. Every string in it is credential-scrubbed. Keys: `spec`,
    `parent`, `entries` (number, removed, reworded, added per entry), `criteria` (`before` and `after`: id to
    words) and `tasks` (name and body as stored, unbuilt tasks only)."""
    if result.inputs is None:
        return None
    path = Path(run_dir) / INPUTS_FILE
    sp.write_json_atomically(str(path), _scrubbed(result.inputs))
    return path


# --- the apply ------------------------------------------------------------------


@dataclass(frozen=True)
class TaskRevision:
    """One task of the worker's revision file: `action` is keep, revise or drop. The three content fields are
    set for a revise only; `explanation` is the worker's words, shown in the notice and never written."""

    name: str
    action: str
    delivers: str | None
    test_contract: str | None
    files: list[str] | None
    explanation: str


@dataclass(frozen=True)
class Edit:
    """One edit apply made (or, for a replay, none): the record, what kind of edit and its text before and after."""

    record: str
    kind: str
    before: str | None
    after: str | None
    explanation: str | None = None

    def as_json(self) -> dict:
        return {
            "record": self.record,
            "kind": self.kind,
            "before": self.before,
            "after": self.after,
            "explanation": self.explanation,
        }


@dataclass
class AdaptResult:
    parent: str
    entries: list[int]
    edits: list[Edit] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    def as_json(self) -> dict:
        return {
            "parent": self.parent,
            "entries": self.entries,
            "edits": [e.as_json() for e in self.edits],
            "kept": self.kept,
            "files": self.files,
        }


def _bad_revision(code: str, what: str) -> Refusal:
    return Refusal(what, code, 1)


def _unsafe(check, value, where: str):
    """`check(value, where)` of a plan_shape field check; its refusal becomes `bad-type` or `unsafe-plan-field`."""
    try:
        return check(value, where)
    except plan_shape._Bad as bad:
        code = "bad-type" if bad.code == "bad-type" else "unsafe-plan-field"
        raise _bad_revision(code, f"{where}: {bad}") from None


def _revised_fields(item: dict) -> tuple[str, str, list[str]]:
    delivers = _unsafe(plan_shape._text, item["delivers"], "delivers")
    if plan_shape._RESOLVES_OPENING.search(delivers):
        raise _bad_revision("unsafe-plan-field", "delivers must not open with a Resolves token")
    contract = _unsafe(plan_shape._text, item["test_contract"], "test_contract")
    if not plan_shape._EXTENDS.match(contract):
        raise _bad_revision("unsafe-plan-field", "the test contract must open with an Extends line")
    if _ends_inside_masked_region(plan_write._contract_lines(contract)):
        raise _bad_revision("unsafe-plan-field", "the test contract leaves a code fence or an HTML comment open")
    files = item["files"]
    if not isinstance(files, list):
        raise _bad_revision("bad-type", "files must be a list")
    for path in files:
        _unsafe(lambda v, where: plan_shape._path(v), path, "files")
        if plan_write._FILE_RE.fullmatch(path) is None or safe_keeping_paths(path) != path:
            raise _bad_revision("unsafe-plan-field", "a files item holds a character a path may not")
    return delivers, contract, list(files)


def _task_revision(item) -> TaskRevision:
    if not isinstance(item, dict):
        raise _bad_revision("bad-type", "a task of the revision must be an object")
    allowed = {"name", "action", "explanation", *REVISION_FIELDS}
    if not {"name", "action"} <= set(item) or set(item) - allowed:
        raise _bad_revision("revision-keys", "a task needs name and action and may hold only the documented keys")
    name, action, explanation = item["name"], item["action"], item.get("explanation", "")
    if not (isinstance(name, str) and isinstance(action, str) and isinstance(explanation, str)):
        raise _bad_revision("bad-type", "name, action and explanation must be strings")
    if action not in ACTIONS:
        raise _bad_revision("bad-action", f"action must be one of {', '.join(ACTIONS)}")
    given = [k for k in REVISION_FIELDS if k in item]
    if (action == "revise" and len(given) != len(REVISION_FIELDS)) or (action != "revise" and given):
        raise _bad_revision("revision-keys", "only a revise carries delivers, test_contract and files, and carries all")
    if not plan_shape.valid_title(name):
        raise _bad_revision("unsafe-plan-field", "a task name must satisfy the title rule")
    delivers = contract = files = None
    if action == "revise":
        delivers, contract, files = _revised_fields(item)
    return TaskRevision(name, action, delivers, contract, files, scrub_credential_shaped(explanation)[:EXPLANATION_MAX])


def load_revision(path) -> list[TaskRevision]:
    """The tasks of the revision file at `path`, each checked: `{"tasks": [{name, action, explanation?, delivers,
    test_contract, files}]}`, a revise carrying the last three and a keep or drop none. Every failure is a
    `Refusal`: `revision-not-readable`, `revision-keys`, `bad-type`, `bad-action`, `duplicate-task` or
    `unsafe-plan-field` (a name failing valid_title, a delivers, test contract or file failing the plan shape's own
    checks, a contract without its Extends line or leaving a fence open, a credential-shaped string)."""
    try:
        raw = Path(path).read_bytes()
        if len(raw) > plan_shape.MAX_PLAN_BYTES:
            raise ValueError
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise _bad_revision("revision-not-readable", "the revision file is not readable JSON within the size cap")
    if not isinstance(doc, dict) or set(doc) != {"tasks"}:
        raise _bad_revision("revision-keys", "the revision file must be one object with exactly the key tasks")
    if not isinstance(doc["tasks"], list):
        raise _bad_revision("bad-type", "tasks must be a list")
    tasks = [_task_revision(item) for item in doc["tasks"]]
    names = [t.name for t in tasks]
    if len(set(names)) != len(names):
        raise _bad_revision("duplicate-task", "a task is named twice in the revision file")
    return tasks


def drop_reason(numbers: list[int]) -> str:
    """The reason a dropped task records, built from the amend's change-history entry numbers alone."""
    return f"the spec's change history {entries_text(numbers)} removed or reworded a criterion this task delivered"


def adapt_sentence(numbers: list[int], dropped: list[str], revised: list[str]) -> str:
    """The sentence the Plan section's Reviewability line gains: the entry numbers and the titles of the tasks
    dropped and revised, nothing a worker or the operator wrote."""
    text = f"Adapted to spec change-history {entries_text(numbers)}"
    if dropped:
        text += f"; dropped: {', '.join(dropped)}"
    if revised:
        text += f"; revised: {', '.join(revised)}"
    return safe(text + ".")


@dataclass(frozen=True)
class _Task:
    sidecar: dict
    raw: str
    body: str
    revision: str


def _read_task(runner, vault: str, name: str) -> _Task:
    sidecar, raw, revision, layer = sw.read_record(runner, vault, f"task/{name}", "task-not-found", personal_only=False)
    body = checklist_gather._unescape(raw) if layer == "shared" else raw
    return _Task(sidecar, raw, body, revision)


def _fresh_unbuilt(runner, vault: str, parent: str, name: str) -> _Task:
    """The task as it stands now, which must still be unbuilt: its status open or ready and the parent's handed-out
    mark not naming it. The status and the mark are read again here, immediately before each write, because a
    task can turn built after the inputs were read and the mark does not move a revision."""
    task = _read_task(runner, vault, name)
    if task.sidecar.get("status") not in UNBUILT_STATUSES or task.sidecar.get("parent") != parent:
        raise Refusal(f"task/{name} is built, so it is not adapted", "built-task", 1)
    if name in handed_out.read_handed_out(runner, parent):
        raise Refusal(f"task/{name} was handed to an executor, so it is not adapted", "built-task", 1)
    return task


def _revised_body(task: _Task, rev: TaskRevision, spec: str, name: str) -> str:
    found = plan_apply._CHILD.fullmatch(task.body)
    if found is None:
        raise Refusal(f"task/{name} is not in the form the plan wrote", "task-unreadable", 1)
    resolves = plan_apply._RESOLVES.findall(found.group(2))
    return plan_write._child_body(
        {"delivers": rev.delivers, "test_contract": rev.test_contract, "files": rev.files, "resolves": resolves}, spec
    )


@dataclass(frozen=True)
class _Run:
    dir: Path
    written: bool


def _json_file(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_runs(run_dirs, parent: str) -> list[_Run]:
    """The runs among `run_dirs` that have gathered their inputs for `parent`, each with whether its plan is
    written. A run with no readable plan-base.json for this parent is not one of them; a write-result.json that
    exists and cannot be read refuses `run-result-unreadable`. A malformed adapted-criteria.json of a run that has
    not written its plan refuses `adapted-criteria-unreadable` when apply writes it, which is its first write."""
    runs = []
    for raw in run_dirs:
        folder = Path(raw)
        base = _json_file(folder / BASE_FILE)
        if not isinstance(base, dict) or base.get("parent") != parent:
            continue
        written = False
        if (folder / RESULT_FILE).exists():
            result = _json_file(folder / RESULT_FILE)
            if not isinstance(result, dict):
                raise Refusal(f"{RESULT_FILE} cannot be read", "run-result-unreadable", 1)
            written = result.get("outcome") == "written"
        plan_write.read_adapted_revisions(folder)
        runs.append(_Run(folder, written))
    return runs


def _extend_reviewability(body: str, sentence: str) -> str | None:
    """`body` with `sentence` at the end of the Plan section's Reviewability line (unchanged when it is there
    already), every other line as it was; None when the section or the line is missing."""
    lines, masked = markdown_section.split_body(body)
    try:
        located = markdown_section.section_range(lines, masked, plan_write.PLAN_HEADING, "duplicate-plan-heading")
    except Exception:
        return None
    if located is None:
        return None
    for i in range(located[0] + 1, located[1]):
        if not masked[i] and lines[i].startswith("**Reviewability:**"):
            if sentence not in lines[i]:
                lines[i] = f"{lines[i].rstrip()} {sentence}"
            return "\n".join(lines)
    return None


def _reviewability_line(body: str) -> str:
    return next((ln for ln in body.splitlines() if ln.startswith("**Reviewability:**")), "")


def _coverage_text(covers: list[str], partial: list[str], observations: list[str]) -> str:
    lines = [f"Covers: {', '.join(covers)}"] if covers else []
    lines += [f"Partially covers: {', '.join(partial)}"] if partial else []
    return "\n".join([*lines, *observations])


def _checked_log_dir(log_dir, revision_path) -> Path:
    """The folder the intent log lives in: required, and never the revision file's folder or one below it, where the
    worker that wrote the file can write too."""
    if log_dir is None:
        raise Refusal("an apply needs a folder for its intent log", "log-dir-missing", 1)
    folder = Path(log_dir).resolve()
    if revision_path is not None:
        attempt = Path(revision_path).resolve().parent
        if folder == attempt or attempt in folder.parents:
            raise Refusal("the intent log may not live where the worker wrote the revision file", "log-dir-unsafe", 1)
    return folder


class _Apply:
    """One apply: everything read and checked up front, then the writes in order, each against a fresh read."""

    def __init__(
        self, runner, plan: AdaptPlan, revision_path, run_dirs, numbers: list[int], vault: str | None, log_dir=None
    ):
        self.runner, self.plan, self.numbers = runner, plan, numbers
        spec = sp.read_spec(runner, plan.spec, vault)
        self.vault, self.spec_body = spec.vault, spec.body
        self.parent_id = f"task/{plan.parent}"
        self.result = AdaptResult(plan.parent, numbers)
        self.landed: list[str] = []
        self.parent_revision = ""
        self.resumed: set[str] = set()
        self.note = followup_dispose._dropped_note(drop_reason(numbers))
        if plan.nothing_left:
            raise Refusal(
                "every criterion the parent covers left the spec, so there is nothing left to build; "
                "remedy: set the slice parent aside, or restore a criterion through /lore:correct, then adapt again",
                "nothing-left",
                1,
            )
        self._require_recorded_revisions()
        if revision_path is None and plan.needs_worker:
            raise Refusal("the plan calls for a worker, so a revision file is needed", "revision-missing", 1)
        self.revs = load_revision(revision_path) if revision_path is not None else []
        self.runs = _read_runs(run_dirs, plan.parent)
        self.written = [r for r in self.runs if r.written]
        digest = hashlib.sha256(
            json.dumps([plan.parent, numbers, [t.__dict__ for t in self.revs]], sort_keys=True).encode()
        ).hexdigest()[:12]
        self.digest = digest
        self.log = IntentLog(_checked_log_dir(log_dir, revision_path) / INTENT_FILE)
        self._judge_revs()
        self._judge_parent()

    # --- the checks, before any write ---

    def _require_recorded_revisions(self) -> None:
        """The plan must hold the revision it read of the parent and of every unbuilt task: a record with none
        recorded cannot be shown unmoved, so it is stale, never unchecked."""
        if self.parent_id not in self.plan.revisions:
            raise Refusal(f"the plan recorded no revision of {self.parent_id}", "stale-parent", 2)
        for name in self.plan.unbuilt:
            if f"task/{name}" not in self.plan.revisions:
                raise Refusal(f"the plan recorded no revision of task/{name}", "stale-task", 2)

    def _judge_revs(self) -> None:
        plan = self.plan
        known = {*plan.unbuilt, *plan.built}
        self.titles: dict[str, str] = {}
        for rev in self.revs:
            if rev.name not in known:
                raise Refusal(f"task/{rev.name} is no child of the parent", "unknown-task", 1)
            if rev.action == "drop" and not plan.touched:
                raise Refusal(
                    f"no covered criterion left the spec or was reworded, so task/{rev.name} has no changed "
                    "criterion behind a drop",
                    "drop-without-change",
                    1,
                )
            if rev.action == "drop" and not rev.explanation.strip():
                raise Refusal(
                    f"a drop of task/{rev.name} needs the worker's explanation of what it left undelivered",
                    "drop-without-explanation",
                    1,
                )
        for rev in sorted(self.revs, key=lambda r: r.name):
            if rev.action == "drop" and self._drop_landed(rev.name):
                sidecar = _read_task(self.runner, self.vault, rev.name).sidecar
                self.titles[rev.name] = str(sidecar.get("title", rev.name))
                continue
            task = _fresh_unbuilt(self.runner, self.vault, plan.parent, rev.name)
            landed = (
                rev.action == "revise"
                and self._dangling("revise", f"task/{rev.name}")
                and _revised_body(task, rev, plan.spec, rev.name) == task.body
            )
            if not landed:
                self._check_unmoved(f"task/{rev.name}", task.revision, "stale-task")
            self.titles[rev.name] = str(task.sidecar.get("title", rev.name))
            if rev.action == "revise":
                _revised_body(task, rev, plan.spec, rev.name)

    def _accepted(self, record_id: str) -> set[str]:
        """The revisions `record_id` may stand at when the adapt writes it: the one the plan read, and the ones the
        adapt's own writes left (the run's intent log, and the parent revision of the latest parent write)."""
        held = {self.plan.revisions[record_id]} if record_id in self.plan.revisions else set()
        return held | self._own_revisions(record_id)

    def _own_revisions(self, record_id: str) -> set[str]:
        """The revisions the adapt's own writes of `record_id` left: the ones its intent log finished, the one a
        write that landed without its done event left (`resumed`), and the parent's latest write."""
        held = self.log.revisions_after(record_id) if self.log is not None else set()
        if record_id == self.parent_id:
            held |= self.resumed | ({self.parent_revision} if self.parent_revision else set())
        return held

    def _dangling(self, kind: str, record_id: str) -> bool:
        """Whether this adapt began the write of `kind` to `record_id` and never logged it done: a process that
        died after the write landed leaves exactly that."""
        key = f"{self.digest}:{kind}:{record_id}"
        return self.log is not None and any(e["key"] == key for e in self.log.dangling())

    def _check_unmoved(self, record_id: str, revision: str, stale: str) -> None:
        if record_id in self.plan.revisions and revision not in self._accepted(record_id):
            raise Refusal(f"{record_id} changed after the adapt was planned", stale, 2)

    def _drop_landed(self, name: str) -> bool:
        return followup_dispose._drop_landed(self.runner, self.vault, name, self.note)

    def _lists(self, cov: parent_coverage.ParentCoverage) -> tuple[list[str], list[str], list[str]]:
        edit = self.plan.covers_edit
        held = set(cov.covers) | set(cov.partial)
        gone = set(edit.dropped) if edit else set()
        return (
            [c for c in cov.covers if c not in gone],
            [c for c in cov.partial if c not in gone],
            [c for c in (edit.dropped if edit else []) if c in held],
        )

    def _certify(self, covers: list[str], partial: list[str]) -> None:
        """The coverage lists left once a criterion is dropped: never empty, and certified against the spec."""
        if not covers and not partial:
            raise Refusal("the adapt would leave the parent covering nothing", "nothing-left", 1)
        parent_coverage.certify_covers(self.spec_body, covers, partial)

    def _judge_parent(self) -> None:
        stored = _stored(self.runner, self.vault, self.plan.parent)
        cov = parent_coverage.ParentCoverage(stored.body)
        covers, partial, dropped = self._lists(cov)
        label, held = _adapted_label(stored.sidecar)  # an unreadable label refuses here, before any write
        self.sentence = adapt_sentence(
            self.numbers,
            [self.titles[r.name] for r in sorted(self.revs, key=lambda r: r.name) if r.action == "drop"],
            [self.titles[r.name] for r in sorted(self.revs, key=lambda r: r.name) if r.action == "revise"],
        )
        covers_landed = not dropped and label is not None and self._dangling("covers", self.parent_id) and (
            ",".join(str(n) for n in sorted({*held, *self.numbers})) == label
        )
        section_landed = (
            bool(self.written)
            and self._dangling("plan-section", self.parent_id)
            and _extend_reviewability(stored.body, self.sentence) == stored.body
        )
        if covers_landed or section_landed:
            self.resumed.add(stored.revision)
        else:
            self._check_unmoved(self.parent_id, stored.revision, "stale-parent")
        if dropped:
            self._certify(covers, partial)
        if self.written:
            plan_apply.read_current(self.runner, self.plan.parent)
            if _extend_reviewability(stored.body, self.sentence) is None:
                raise Refusal("the parent's plan section has no Reviewability line", "no-plan", 1)

    # --- the writes ---

    def _logged(self, kind: str, record_id: str, write) -> None:
        key = f"{self.digest}:{kind}:{record_id}"
        if self.log is not None:
            self.log.intent(key, kind, self._revisions([record_id]))
        write()
        if self.log is not None:
            self.log.done(key, kind, self._revisions([record_id]))

    def _revisions(self, ids: list[str]) -> dict[str, str]:
        return {i: sw.read_record(self.runner, self.vault, i, "record-not-found", personal_only=False)[2] for i in ids}

    def _update(
        self, record_id: str, revision: str, extra: list[str], body: str | None, *, missing: str, stale: str,
        failed: str, what: str,
    ) -> None:
        """One `lore record update --base revision` of `record_id`. A refusal names `stale` when the record moved
        since it was read, else `failed`."""
        argv = [*sw.update_argv(record_id, self.vault, revision), *extra]
        done = sw.write_record(self.runner, argv, body)
        if done is not None and done.returncode == 0:
            return
        sw.refuse_if_base_rejected(done)
        if sw.revision_changed(self.runner, self.vault, record_id, revision, missing):
            raise Refusal(f"{record_id} changed after it was read", stale, 2)
        raise Refusal(f"lore could not {what} {record_id}", failed, 2)

    def _task_write(self, name: str, task: _Task, body: str | None, extra: list[str], what: str) -> None:
        self._update(
            f"task/{name}", task.revision, extra, body,
            missing="task-not-found", stale="stale-task", failed="child-write-failed", what=what,
        )

    def _revise(self, rev: TaskRevision) -> None:
        task = _fresh_unbuilt(self.runner, self.vault, self.plan.parent, rev.name)
        body = _revised_body(task, rev, self.plan.spec, rev.name)
        if body == task.body:
            return
        self._check_unmoved(f"task/{rev.name}", task.revision, "stale-task")
        self._logged("revise", f"task/{rev.name}", lambda: self._task_write(rev.name, task, body, [], "update"))
        self.landed.append(f"task/{rev.name} revised")
        self.result.edits.append(
            Edit(f"task/{rev.name}", "revise", _scrubbed(task.body), _scrubbed(body), rev.explanation)
        )

    def _drop(self, rev: TaskRevision) -> None:
        if self._drop_landed(rev.name):
            return
        task = _fresh_unbuilt(self.runner, self.vault, self.plan.parent, rev.name)
        self._check_unmoved(f"task/{rev.name}", task.revision, "stale-task")
        diff = followup_dispose._appending_diff(task.raw, [f"## Dropped\n\n{self.note}\n"])

        def write() -> None:
            self._task_write(rev.name, task, diff, ["--status", "dropped", "--diff"], "drop")
            if not self._drop_landed(rev.name):
                raise Refusal(f"lore could not drop task/{rev.name}", "child-write-failed", 2)

        self._logged("drop", f"task/{rev.name}", write)
        self.landed.append(f"task/{rev.name} dropped")
        after = f"{task.body.rstrip(chr(10))}\n\n## Dropped\n\n{self.note}\n"
        self.result.edits.append(
            Edit(f"task/{rev.name}", "drop", _scrubbed(task.body), _scrubbed(after), rev.explanation)
        )

    def _write_parent(self, stored: plan_write.ParentRead, body: str | None, labels: dict[str, str]) -> None:
        extra = [arg for key, value in labels.items() for arg in ("--label", f"{key}={value}")]
        self._update(
            self.parent_id, stored.revision, extra, body,
            missing="parent-not-found", stale="stale-parent", failed="parent-write-failed", what="write",
        )
        after = _stored(self.runner, self.vault, self.plan.parent)
        if after.body != (stored.body if body is None else body):
            raise Refusal(f"{self.parent_id} changed after the adapt wrote it", "stale-parent", 2)
        self.parent_revision = after.revision

    def _note_revision(self) -> None:
        """Append the revision the adapt's own parent write produced (read once, straight after that write, and only
        when the body held is the body written) to each gathered run's adapted-revisions.json, keeping every entry
        another writer made."""
        revision = self.parent_revision
        for run in self.runs:
            held = plan_write.read_adapted_revisions(run.dir)
            if revision not in held:
                sp.write_json_atomically(str(run.dir / plan_write.ADAPTED_FILE), [*held, revision])
                self.result.files.append(f"{run.dir.name}/{plan_write.ADAPTED_FILE}")

    def _plan_section(self) -> None:
        stored = _stored(self.runner, self.vault, self.plan.parent)
        body = _extend_reviewability(stored.body, self.sentence)
        if body is not None and body != stored.body:
            self._check_unmoved(self.parent_id, stored.revision, "stale-parent")
            self._logged("plan-section", self.parent_id, lambda: self._write_parent(stored, body, {}))
            self.landed.append(f"{self.parent_id} plan section")
            self.result.edits.append(Edit(
                self.parent_id, "plan-section", _reviewability_line(stored.body), _reviewability_line(body)
            ))
            self._note_revision()
        current = plan_apply.read_current(self.runner, self.plan.parent)
        doc = {**current.plan, "design_doc": None, "design_doc_repo": None}
        for run in self.written:
            sp.write_json_atomically(str(run.dir / ADAPTED_PLAN_FILE), doc)
            self.result.files.append(f"{run.dir.name}/{ADAPTED_PLAN_FILE}")

    def _covers(self) -> None:
        stored = _stored(self.runner, self.vault, self.plan.parent)
        cov = parent_coverage.ParentCoverage(stored.body)
        covers, partial, dropped = self._lists(cov)
        label, held = _adapted_label(stored.sidecar)
        value = ",".join(str(n) for n in sorted({*held, *self.numbers}))
        body = stored.body
        gone_lines = [
            cov.lines[cov.obs_lines[c]]
            for c in self.plan.observation_lines_to_drop
            if c in dropped and c in cov.obs_lines
        ]
        if dropped:
            self._certify(covers, partial)
            lines: list[str | None] = list(cov.lines)
            for c in self.plan.observation_lines_to_drop:
                if c in dropped and c in cov.obs_lines:
                    lines[cov.obs_lines[c]] = None
            lines = cov.rewrite_lists(lines, covers, partial)
            body = "\n".join(line for line in lines if line is not None)
        if body == stored.body and value == label:
            if stored.revision in self._own_revisions(self.parent_id):
                self.parent_revision = stored.revision
                self._note_revision()
            return
        self._check_unmoved(self.parent_id, stored.revision, "stale-parent")
        labels = {ADAPTED_LABEL: value}
        self._logged(
            "covers", self.parent_id,
            lambda: self._write_parent(stored, None if body == stored.body else body, labels),
        )
        self.landed.append(f"{self.parent_id} covers")
        if body != stored.body:
            self.result.edits.append(Edit(
                self.parent_id, "covers",
                _scrubbed(_coverage_text(cov.covers, cov.partial, gone_lines)),
                _scrubbed(_coverage_text(covers, partial, [])),
            ))
        self.result.edits.append(Edit(self.parent_id, "adapted-entries", label, value))
        self._note_revision()

    def _criteria(self) -> None:
        """The criteria before and after, for each run that has gathered its inputs and not yet written its plan."""
        criteria = self.plan.criteria or {"before": {}, "after": {}}
        for run in self.runs:
            if run.written:
                continue
            path = run.dir / ADAPTED_CRITERIA_FILE
            held = plan_write.read_adapted_criteria(run.dir) or {"entries": [], "criteria": {"before": {}, "after": {}}}
            before = {**criteria["before"], **held["criteria"]["before"]}
            gone = set(criteria["before"]) - set(criteria["after"])
            after = {**held["criteria"]["after"], **criteria["after"]}
            doc = {
                "entries": sorted({*held["entries"], *self.numbers}),
                "criteria": {"before": before, "after": {k: v for k, v in after.items() if k not in gone}},
            }
            sp.write_json_atomically(str(path), _scrubbed(doc))
            self.result.files.append(f"{run.dir.name}/{ADAPTED_CRITERIA_FILE}")
            self.landed.append(f"{run.dir.name}/{ADAPTED_CRITERIA_FILE} criteria")

    def run(self) -> AdaptResult:
        try:
            self._criteria()
            for rev in sorted(self.revs, key=lambda r: r.name):
                if rev.action == "revise":
                    self._revise(rev)
                elif rev.action == "drop":
                    self._drop(rev)
                else:
                    self.result.kept.append(rev.name)
            if self.written:
                self._plan_section()
            self._covers()
        except Refusal as r:
            if not self.landed:
                raise
            raise Refusal(f"{r}; landed: {'; '.join(self.landed)}", r.reason_code, r.exit_code) from None
        return self.result


def apply_adaptation(
    runner, plan: AdaptPlan, revision_path, run_dirs, entries, vault: str | None = None, log_dir=None
) -> AdaptResult:
    """Apply the adaptation `plan` calls for. `revision_path` is the worker's revision file (None when the plan
    called for no worker); `run_dirs` the run directories of the plan runs open for the parent; `entries` the
    change-history entry numbers the plan was made for; `log_dir` the folder the intent log (`adapt-intent.jsonl`)
    lives in: required (`log-dir-missing`), and a folder the worker cannot write, so never the revision file's
    folder or one below it (`log-dir-unsafe`). Every check runs before the
    first write, so a refusal writes nothing, and that includes a record (the parent or an unbuilt task) that
    moved since the plan read it: `stale-parent` or `stale-task`, unless the move is one of the adapt's own
    logged writes. The writes then run in this order, each against a fresh read and a fresh `--base` revision:
    the adapted criteria into each open plan run that has not written its plan (first, so a stop later leaves
    that run refusing to write until it has revised for them), unbuilt task revisions and drops (a task's status
    and the parent's handed-out mark re-read immediately before its write), the parent's Plan section when a run
    has written its plan, then the parent's covers lines, observation lines and `craft/adapted-entries` label in
    one write. A refusal after a write names what landed. Rerunning with the same plan resumes: what landed is
    not written again. Returns the `AdaptResult`."""
    numbers = _checked_numbers(entries)
    if not numbers:
        raise Refusal("an apply names at least one entry", "bad-entry", 2)
    return _Apply(runner, plan, revision_path, run_dirs, numbers, vault, log_dir).run()


def apply_command(args, runner) -> int:
    numbers = parse_entry_numbers(args.entries)
    got = plan_adaptation(runner, args.spec, args.parent, numbers, args.vault)
    result = apply_adaptation(
        runner, got, args.revision, args.run_dir or [], numbers, args.vault, log_dir=args.log_dir
    )
    print(json.dumps(result.as_json(), indent=2))
    return 0


def read_command(args, runner) -> int:
    numbers = parse_entry_numbers(args.entries)
    doc = read_adaptation(runner, args.spec, args.parent, numbers, args.vault)
    print(json.dumps(doc, indent=2))
    return 0


def plan_command(args, runner) -> int:
    numbers = parse_entry_numbers(args.entries)
    result = plan_adaptation(runner, args.spec, args.parent, numbers, args.vault)
    written = write_adapt_inputs(result, args.run_dir) if args.run_dir else None
    print(json.dumps(result.as_json(written.name if written else None), indent=2))
    return 0


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    common = _Parser(add_help=False)
    common.add_argument("--spec", required=True)
    common.add_argument("--parent", required=True)
    common.add_argument("--entries", required=True)
    common.add_argument("--vault")
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    sub.add_parser("read", parents=[common])
    sub.add_parser("plan", parents=[common]).add_argument("--run-dir")
    w = sub.add_parser("apply", parents=[common])
    w.add_argument("--revision")
    w.add_argument("--run-dir", action="append")
    w.add_argument("--log-dir")
    return ap.parse_args(argv)


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        return {"plan": plan_command, "apply": apply_command}.get(args.command, read_command)(args, runner)
    except Refusal as r:
        return emit_refusal(PROG, r)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
