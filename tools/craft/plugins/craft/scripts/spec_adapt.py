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

This module is also the library the plan and build rituals use: `read_adaptation` and `parse_adapted_entries`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_gather  # noqa: E402
import covers_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import parent_coverage  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "spec_adapt.py"
ADAPTED_LABEL = "craft/adapted-entries"
_NUMBER_RE = re.compile(r"[1-9][0-9]{0,8}")
_DIFF_CRITERION_RE = re.compile(r"^([-+])(- \*\*AC\d+\.\*\*.*)$")
_ID_RE = re.compile(r"^- \*\*(AC\d+)\.\*\*")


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
    return {
        "spec": read.name,
        "parent": parent_name,
        "entries": [_entry_facts(runner, read, layer, history, n) for n in wanted],
        "not-adapted": [
            n
            for n, entry in enumerate(history, 1)
            if n not in wanted and n not in adapted and entry["at"] >= baseline
        ],
    }


def _layer(runner, read: sp.SpecRead) -> str:
    return sw.read_record(runner, read.vault, f"spec/{read.name}", "spec-not-found", personal_only=False)[3]


def read_command(args, runner) -> int:
    numbers = parse_entry_numbers(args.entries)
    doc = read_adaptation(runner, args.spec, args.parent, numbers, args.vault)
    print(json.dumps(doc, indent=2))
    return 0


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    p = sub.add_parser("read")
    p.add_argument("--spec", required=True)
    p.add_argument("--parent", required=True)
    p.add_argument("--entries", required=True)
    p.add_argument("--vault")
    return ap.parse_args(argv)


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        return read_command(args, runner)
    except Refusal as r:
        return emit_refusal(PROG, r)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
