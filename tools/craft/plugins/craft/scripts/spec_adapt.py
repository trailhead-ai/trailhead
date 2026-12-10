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
`entry-not-found`, `already-adapted`, `spec-not-ready`, `not-a-slice-parent`, `adapted-entries-unreadable` (2),
`malformed-change-history` (2), `lore-failed` / `lore-missing` / `lore-timeout` (2), `invalid-name` (2). A
refusal prints `spec_adapt.py: reason: ...` and `spec_adapt.py: reason-code: ...` on stderr and prints no facts.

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

This module is also the library the plan and build rituals use: `read_adaptation`, `parse_adapted_entries`,
`plan_adaptation` and `write_adapt_inputs`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_gather  # noqa: E402
import covers_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import handed_out  # noqa: E402
import parent_coverage  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "spec_adapt.py"
ADAPTED_LABEL = "craft/adapted-entries"
_NUMBER_RE = re.compile(r"[1-9][0-9]{0,8}")
_DIFF_CRITERION_RE = re.compile(r"^([-+])(- \*\*AC\d+\.\*\*.*)$")
_ID_RE = re.compile(r"^- \*\*(AC\d+)\.\*\*")
INPUTS_FILE = "adapt-inputs.json"
UNBUILT_STATUSES = ("open", "ready")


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
    if read.sidecar.get("status") != "ready":
        raise Refusal("the spec is not ready", "spec-not-ready", 1)
    parent_sidecar = _read_parent(runner, read, parent_name)
    label = gather._labels(parent_sidecar).get(ADAPTED_LABEL)
    adapted = parse_adapted_entries(label) if label is not None else []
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
    parent's craft/handed-out mark does not name; `built` is every other child. `needs_worker` is set when the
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

    def as_json(self, inputs_file: str | None = None) -> dict:
        edit = self.covers_edit
        return {
            "spec": self.spec,
            "parent": self.parent,
            "covers-edit": None if edit is None else {"covers": edit.covers, "partial": edit.partial, "dropped": edit.dropped},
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
    coverage = parent_coverage.ParentCoverage(_stored(runner, read.vault, name).body)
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
            "criteria": _criteria_words(facts, _criterion_map(read.body)),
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
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    p = sub.add_parser("read")
    p.add_argument("--spec", required=True)
    p.add_argument("--parent", required=True)
    p.add_argument("--entries", required=True)
    p.add_argument("--vault")
    q = sub.add_parser("plan")
    q.add_argument("--spec", required=True)
    q.add_argument("--parent", required=True)
    q.add_argument("--entries", required=True)
    q.add_argument("--vault")
    q.add_argument("--run-dir")
    return ap.parse_args(argv)


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        return (plan_command if args.command == "plan" else read_command)(args, runner)
    except Refusal as r:
        return emit_refusal(PROG, r)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
