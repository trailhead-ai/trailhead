#!/usr/bin/env python3
"""Gauntlet judge: the file check the judge worker's judgement must pass, and the numbering of its design changes.

The judge worker is given one file, the run directory's `judge-inputs.json` (the spec and the reviewers' reports,
written by gauntlet_findings.collect), and leaves `judgement.json`. Each finding of each report is placed once, either
into a design change or into the fine list. A finding is named `<reviewer>:<its id>` (for example `attacker:F1`),
because every reviewer numbers its own findings from F1.

    judgement.json   {"design_changes": [CHANGE, ...], "fine": [PLACED, ...]}
    PLACED           {"id": "<reviewer>:F<n>", "touches": T}. T says what the finding touches: one of DIRECTION_TAGS
                     (problem, objectives, non-goals, decisions, criterion-added, criterion-removed, or direction for
                     any other finding that meets the direction test) or `wording`, the tag of a finding that only
                     changes how something is worded.
    CHANGE           {heading, kind, does, why, recommendation, reason, edits, findings} and optionally quote, options,
                     reasoning, same_as. `kind` is `revisits` (the change revisits something the spec settles; `quote`
                     must then be a substring of the spec body, the settled decision in the spec's own wording) or
                     `decides` (the change decides something the spec leaves open; `options` must then hold at least
                     two {text, cost, recommended} with exactly one marked recommended). `edits` is a list of
                     {before, after} exact replacements; each `before` occurs in the spec body exactly once. `findings`
                     is a list of PLACED. `reasoning` is the full reasoning a security finding's change must carry.
                     `same_as` names the held number of an earlier round's design change this one is the same as.

The direction test: a finding tagged with any of DIRECTION_TAGS is a design change (any severity), and a finding tagged
`wording` may not be one; a finding of the attacker lens is always its own design change, alone in it, with non-empty
`reasoning`, whatever its tag. heading, does, why, quote, recommendation, reason, reasoning and every option's text and
cost hold no finding identifier and no criterion number, because the direction stop's message names none; a quote that
holds one is refused so the judge retries with the criterion in its own words. Every finding of every report appears
exactly once across the design changes and the fine list.

`check_file(path, run_dir)` returns None when the file holds, or (reason-code, reason), which makes the run engine retry
the worker. It reads `judge-inputs.json` and, for `same_as`, `design-changes.json` from `run_dir`; without a readable
inputs file it refuses `inputs-missing`. Codes: file-not-readable, bad-keys, bad-type, unsafe-text, inputs-missing,
unknown-finding, repeated-finding, unplaced-finding, bad-touches, wording-as-design-change, direction-in-fine-list,
attacker-in-fine-list, attacker-not-alone, no-reasoning, bad-kind, no-quote, quote-not-in-spec, bad-options,
no-recommendation, identifier-in-message, edit-not-found, edit-ambiguous, bad-same-as, held-unreadable.

`assign_numbers(held, changes)` is the numbering: a change with `same_as` keeps that held number, a new one takes the
next number after the highest ever held (a number is never reused), so a first round numbers 1..n in order. A `same_as`
that is not a held number, or is named twice, is refused `bad-same-as`.

`number(run_dir, folder)` is the number step's work: it checks the judgement in the accepted attempt `folder`, numbers
its changes against the run's `design-changes.json` and writes that file ({judgement, numbers, design_changes}: every
change ever numbered, each as {number, ...the change without same_as}). Run again over the same attempt it changes
nothing and returns the same numbers, so a resumed run never numbers a round twice. It returns (outcome, fields):
`numbered` (fields `numbers`, `design-changes`), or `refused` (`reason-code`, `remedy`); nothing is written on a
refusal.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import markdown_section  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import safe_keeping_paths  # noqa: E402

JUDGEMENT_FILE = "judgement.json"
HELD_FILE = "design-changes.json"
JUDGE_INPUTS_FILE = "judge-inputs.json"
SECURITY_LENS = "attacker"
DIRECTION_TAGS = (
    "problem", "objectives", "non-goals", "decisions", "criterion-added", "criterion-removed", "direction"
)
WORDING = "wording"
KINDS = ("revisits", "decides")
MAX_TEXT = 1000
MAX_LONG = 4000
OWNED_SECTIONS = ("waiting", "human-only approvals", "gauntlet")
_HEADING = re.compile(r"^ {0,3}(#{1,2})[ \t]+(.*?)[ \t]*#*[ \t]*$")
MAX_FILE_BYTES = 256 * 1024
_TOP_KEYS = {"design_changes", "fine"}
_REQUIRED = {"heading", "kind", "does", "why", "edits", "findings"}
_OPTIONAL = {"quote", "options", "reasoning", "same_as", "recommendation", "reason"}
_MESSAGE_FIELDS = ("heading", "does", "why", "quote", "recommendation", "reason")
_FINDING_IN_TEXT = re.compile(r"(?<![A-Za-z0-9])F[1-9][0-9]*(?![A-Za-z0-9])", re.I)
_CRITERION_IN_TEXT = re.compile(
    r"(?<![A-Za-z0-9])AC[ -]?[0-9]+(?![A-Za-z0-9])|(?<![A-Za-z0-9])criteri(?:on|a)\s+#?[0-9]+", re.I
)
REMEDIES = {
    "file-not-readable": "write judgement.json as one JSON object in the attempt folder",
    "bad-keys": "use exactly the keys the procedure names: design_changes and fine at the top, and in a design "
                "change heading, kind, does, why, recommendation, reason, edits, findings and optionally quote, "
                "options, reasoning and same_as",
    "bad-type": "correct the value the reason names",
    "unsafe-text": "write each text as one plain line with no credential-like text",
    "inputs-missing": "the run holds no readable judge-inputs.json; run the review again",
    "unknown-finding": "name a finding as <reviewer>:<its id>, for a finding the reports hold",
    "repeated-finding": "place each finding once, in one design change or in the fine list",
    "unplaced-finding": "place every finding of every report, in a design change or in the fine list",
    "bad-touches": "tag each finding with one of problem, objectives, non-goals, decisions, criterion-added, "
                   "criterion-removed, direction or wording",
    "wording-as-design-change": "a finding that only changes wording goes in the fine list, not in a design change",
    "direction-in-fine-list": "a finding that touches the problem, objectives, non-goals or decisions, adds or removes "
                              "a criterion, or meets the direction test is a design change, not a fine-list entry",
    "attacker-in-fine-list": "every attacker finding, at any severity, is its own design change",
    "attacker-not-alone": "an attacker finding is the only finding of its design change",
    "no-reasoning": "give a design change that holds an attacker finding its full reasoning in `reasoning`",
    "bad-kind": "a design change's kind is revisits or decides",
    "no-quote": "a design change that revisits a settled decision quotes that decision in `quote`",
    "quote-not-in-spec": "copy the settled decision from the spec exactly, character for character",
    "bad-options": "a design change that decides an open item lists at least two options, each with text and cost, "
                   "and marks exactly one recommended",
    "no-recommendation": "give every design change a recommendation and the reason for it",
    "identifier-in-message": "write heading, does, why, quote, recommendation, reason, reasoning and the options' text "
                             "and cost with no finding identifier and no criterion number; say what the criterion "
                             "says in its own words",
    "edit-not-found": "an edit's before text is copied from the spec exactly and is not empty",
    "edit-in-owned-section": "do not edit Waiting, Human-only approvals or Gauntlet; a script writes them",
    "edit-ambiguous": "an edit's before text occurs in the spec exactly once; lengthen it until it does",
    "bad-same-as": "same_as names a number held from an earlier round, once; a new design change names none",
    "held-unreadable": "the run's design-changes.json cannot be read; start the review again",
    "judgement-missing": "the run holds no accepted judgement; run the review again",
}


class _Bad(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


def _read_json(path: Path, code: str) -> dict:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _Bad(code, f"{path.name} is missing, too large or not JSON") from None
    if not isinstance(doc, dict):
        raise _Bad(code, f"{path.name} is not one JSON object")
    return doc


def _text(value, where: str, code: str = "bad-type", limit: int = MAX_TEXT, plain: bool = True,
          credentials: bool = True) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Bad(code, f"{where} must be a non-empty string")
    if len(value) > limit:
        raise _Bad("bad-type", f"{where} is over {limit} characters")
    if any((ord(c) < 32 and (plain or c not in "\n\t")) or ord(c) == 127 for c in value):
        raise _Bad("unsafe-text", f"{where} must hold no control character{' and be one line' if plain else ''}")
    if credentials and safe_keeping_paths(value) != value:
        raise _Bad("unsafe-text", f"{where} must hold no credential-like text")
    return value


def _inputs(run_dir: Path | None) -> tuple[str, dict[str, str]]:
    """(the spec body, {`<reviewer>:<id>`: reviewer}) from the run's judge inputs."""
    if run_dir is None:
        raise _Bad("inputs-missing", "the run directory's judge-inputs.json is needed to judge against")
    try:
        doc = _read_json(Path(run_dir) / JUDGE_INPUTS_FILE, "inputs-missing")
        refs = {f"{r['reviewer']}:{f['id']}": r["reviewer"] for r in doc["reports"] for f in r["findings"]}
        body = doc["body"]
    except (_Bad, KeyError, TypeError):
        raise _Bad("inputs-missing", "the run's judge-inputs.json is missing or does not hold the reports") from None
    if not isinstance(body, str):
        raise _Bad("inputs-missing", "the run's judge-inputs.json holds no spec body")
    return body, refs


def _held(run_dir: Path) -> tuple[dict, dict[int, dict]]:
    """(the held file, {held number: its entry}); an absent file holds nothing."""
    path = Path(run_dir) / HELD_FILE
    if not path.exists() and not path.is_symlink():
        return {}, {}
    doc = _read_json(path, "held-unreadable")
    try:
        return doc, {int(c["number"]): c for c in doc["design_changes"]}
    except (KeyError, TypeError, ValueError):
        raise _Bad("held-unreadable", f"{HELD_FILE} does not hold numbered design changes") from None


def assign_numbers(held, changes) -> list[int]:
    """The number of each of `changes`, in order, given the numbers `held` from earlier rounds."""
    held = set(held)
    top = max(held, default=0)
    numbers: list[int] = []
    named: set[int] = set()
    for change in changes:
        same = change.get("same_as") if isinstance(change, dict) else None
        if same is None:
            top += 1
            numbers.append(top)
            continue
        if isinstance(same, bool) or not isinstance(same, int) or same not in held or same in named:
            raise _Bad("bad-same-as", "same_as must name a held number, once, and a new design change names none")
        named.add(same)
        numbers.append(same)
    return numbers


def _no_identifier(value: str, field: str) -> None:
    if _FINDING_IN_TEXT.search(value) or _CRITERION_IN_TEXT.search(value):
        raise _Bad("identifier-in-message", f"{field} names a finding identifier or a criterion number")


def _placed(raw, refs: dict[str, str], where: str) -> tuple[str, str]:
    if not isinstance(raw, dict) or set(raw) != {"id", "touches"}:
        raise _Bad("bad-keys", f"a finding in {where} is {{id, touches}}")
    if not isinstance(raw["id"], str):
        raise _Bad("bad-type", "a finding's id must be a string")
    if raw["id"] not in refs:
        raise _Bad("unknown-finding", f"no reviewer reported a finding named {raw['id'][:40]!r}")
    if raw["touches"] not in (*DIRECTION_TAGS, WORDING):
        raise _Bad("bad-touches", "a finding's touches is one of the direction tags or wording")
    return raw["id"], raw["touches"]


def _options(raw, kind: str) -> None:
    if raw is None and kind != "decides":
        return
    if not isinstance(raw, list):
        raise _Bad("bad-options", "a design change that decides an open item lists its options")
    marked = 0
    for option in raw:
        if not isinstance(option, dict) or not {"text", "cost"} <= set(option) <= {"text", "cost", "recommended"}:
            raise _Bad("bad-options", "an option is {text, cost} and optionally recommended")
        _text(option["text"], "an option's text", "bad-options")
        _text(option["cost"], "an option's cost", "bad-options")
        flag = option.get("recommended", False)
        if not isinstance(flag, bool):
            raise _Bad("bad-options", "recommended is true or false")
        marked += flag
    if kind == "decides" and (len(raw) < 2 or marked < 1):
        raise _Bad("bad-options", "an open item lists at least two options and marks exactly one recommended")
    if marked > 1:
        raise _Bad("bad-options", "at most one option is recommended")


def sections(body: str) -> dict[str, tuple[str, str]]:
    """{casefolded name: (name as written, the section's text)} for each level-1 or level-2 section; the lines before
    the first heading are the section named ''. A name met twice holds both texts."""
    lines, masked = markdown_section.split_body(body)
    found: dict[str, tuple[str, list[str]]] = {"": ("", [])}
    current = ""
    for line, fenced in zip(lines, masked):
        match = None if fenced else _HEADING.match(line)
        if match:
            name = match.group(2).strip()
            current = ("# " if len(match.group(1)) == 1 else "") + " ".join(name.casefold().split())
            found.setdefault(current, (name, []))
        found[current][1].append(line)
    return {key: (name, "\n".join(text)) for key, (name, text) in found.items()}


def changed_sections(before: str, after: str) -> list[tuple[str, str]]:
    a, b = sections(before), sections(after)
    empty = ("", "")
    return [(key, (b.get(key) or a[key])[0]) for key in {**a, **b} if a.get(key, empty)[1] != b.get(key, empty)[1]]


def _edits(raw, body: str) -> None:
    if not isinstance(raw, list):
        raise _Bad("bad-type", "edits must be a list")
    for edit in raw:
        if not isinstance(edit, dict) or set(edit) != {"before", "after"}:
            raise _Bad("bad-keys", "an edit is {before, after}")
        for side in ("before", "after"):
            if not isinstance(edit[side], str):
                raise _Bad("bad-type", f"an edit's {side} must be a string")
            _text(edit[side] or "-", f"an edit's {side}", limit=MAX_LONG, plain=False, credentials=False)
        count = body.count(edit["before"]) if edit["before"] else 0
        if count == 0:
            raise _Bad("edit-not-found", "an edit's before text is not in the spec")
        if count > 1:
            raise _Bad("edit-ambiguous", f"an edit's before text occurs {count} times in the spec")
        moved = body.replace(edit["before"], edit["after"], 1)
        if any(key in OWNED_SECTIONS for key, _ in changed_sections(body, moved)):
            raise _Bad("edit-in-owned-section", "an edit is inside a section a script writes")


def _change(raw, index: int, body: str, refs: dict[str, str]) -> list[tuple[str, str]]:
    where = f"design change {index + 1}"
    if not isinstance(raw, dict) or not _REQUIRED <= set(raw) <= _REQUIRED | _OPTIONAL:
        raise _Bad("bad-keys", f"{where} must hold the required keys and no others")
    for field in ("heading", "does", "why"):
        _text(raw[field], f"{where}'s {field}")
    kind = raw["kind"]
    if kind not in KINDS:
        raise _Bad("bad-kind", f"{where}'s kind is revisits or decides")
    for field in ("recommendation", "reason"):
        _text(raw.get(field), f"{where}'s {field}", "no-recommendation")
    if "quote" in raw or kind == "revisits":
        if raw.get("quote") is None:
            raise _Bad("no-quote", f"{where} revisits a settled decision and must quote it")
        _text(raw["quote"], f"{where}'s quote", "no-quote")
        if raw["quote"] not in body:
            raise _Bad("quote-not-in-spec", f"{where}'s quote is not a substring of the spec")
    for field in _MESSAGE_FIELDS:
        if field in raw:
            _no_identifier(raw[field], f"{where}'s {field}")
    _options(raw.get("options"), kind)
    _edits(raw["edits"], body)
    if "reasoning" in raw:
        _text(raw["reasoning"], f"{where}'s reasoning", "no-reasoning", MAX_LONG, plain=False)
        _no_identifier(raw["reasoning"], f"{where}'s reasoning")
    for n, option in enumerate(raw.get("options") or [], 1):
        for field in ("text", "cost"):
            _no_identifier(option[field], f"{where}'s option {n}'s {field}")
    if not isinstance(raw["findings"], list) or not raw["findings"]:
        raise _Bad("bad-type", f"{where}'s findings must be a non-empty list")
    return [_placed(f, refs, where) for f in raw["findings"]]


def _validate(path: Path, run_dir: Path | None) -> tuple[dict, dict[int, dict]]:
    doc = _read_json(Path(path), "file-not-readable")
    if set(doc) != _TOP_KEYS:
        raise _Bad("bad-keys", "judgement.json must have exactly the keys design_changes and fine")
    if not isinstance(doc["design_changes"], list) or not isinstance(doc["fine"], list):
        raise _Bad("bad-type", "design_changes and fine must be lists")
    body, refs = _inputs(run_dir)
    in_changes = [(i, _change(raw, i, body, refs)) for i, raw in enumerate(doc["design_changes"])]
    in_fine = [_placed(raw, refs, "the fine list") for raw in doc["fine"]]
    seen: set[str] = set()
    for fid, _ in [p for _, found in in_changes for p in found] + in_fine:
        if fid in seen:
            raise _Bad("repeated-finding", f"{fid} is placed more than once")
        seen.add(fid)
    if seen != set(refs):
        raise _Bad("unplaced-finding", f"{sorted(set(refs) - seen)[0]} is placed nowhere")
    for fid, tag in in_fine:
        if refs[fid] == SECURITY_LENS:
            raise _Bad("attacker-in-fine-list", f"{fid} comes from the attacker lens and is its own design change")
        if tag != WORDING:
            raise _Bad("direction-in-fine-list", f"{fid} touches the direction and is a design change")
    for index, found in in_changes:
        change = doc["design_changes"][index]
        for fid, tag in found:
            if refs[fid] == SECURITY_LENS:
                if len(found) > 1:
                    raise _Bad("attacker-not-alone", f"{fid} comes from the attacker lens and stands alone")
                if not isinstance(change.get("reasoning"), str) or not change["reasoning"].strip():
                    raise _Bad("no-reasoning", f"the design change for {fid} carries its full reasoning")
            elif tag == WORDING:
                raise _Bad("wording-as-design-change", f"{fid} only changes wording and is not a design change")
    held_doc, held = _held(run_dir)
    assign_numbers(held, doc["design_changes"])
    return doc, held


def check_file(path: Path, run_dir: Path | None = None) -> tuple[str, str] | None:
    """None when the judgement.json at `path` holds, or (reason-code, reason)."""
    try:
        _validate(path, run_dir)
    except _Bad as bad:
        return bad.code, str(bad)
    return None


def _refused(code: str) -> tuple[str, dict[str, list[str]]]:
    return "refused", {"reason-code": [code], "remedy": [REMEDIES[code]]}


def _marker(run_dir: Path, folder: Path) -> str:
    try:
        return str(Path(folder).resolve().relative_to(Path(run_dir).resolve()))
    except ValueError:
        return str(folder)


def number(run_dir: Path, folder: Path) -> tuple[str, dict[str, list[str]]]:
    run_dir = Path(run_dir)
    path = run_dir / HELD_FILE
    try:
        held_doc, held = _held(run_dir)
        marker = _marker(run_dir, folder)
        if held_doc.get("judgement") == marker:
            return "numbered", {"numbers": [str(n) for n in held_doc.get("numbers", [])], "design-changes": [str(path)]}
        doc, _ = _validate(Path(folder) / JUDGEMENT_FILE, run_dir)
        numbers = assign_numbers(held, doc["design_changes"])
    except _Bad as bad:
        return _refused(bad.code)
    for change, n in zip(doc["design_changes"], numbers):
        held[n] = {"number": n, **{k: v for k, v in change.items() if k != "same_as"}}
    sp.write_json_atomically(str(path), {"judgement": marker, "numbers": numbers,
                                         "design_changes": [held[n] for n in sorted(held)]})
    return "numbered", {"numbers": [str(n) for n in numbers], "design-changes": [str(path)]}
