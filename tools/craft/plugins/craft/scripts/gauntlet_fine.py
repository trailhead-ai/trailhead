#!/usr/bin/env python3
"""Gauntlet fine pass: the drafter's file check, the script that decides from each drafted edit where it goes, and the
fine stop's message and page.

After the direction is settled (the write step) or holds (the go step), the fine worker drafts wording edits and class
proposals against the spec as it then reads. `prepare` writes its one input, the run directory's `fine-inputs.json`:

    spec, title, revision, body   the spec as it reads now, direction edits applied
    findings                      the findings the judge put in the fine list, each {id, severity, text}
    criteria                      the criteria whose check is a manual check and that carry no class, each {id, text}
                                  (the ones a class proposal may be made for)

The worker leaves `fine-draft.json`:

    {"gist": one line, "edits": [{"before", "after", "findings": ["<reviewer>:F<n>", ...]}], "classes": [PROPOSAL, ...]}

an edit being an exact replacement (its `before` occurs exactly once in the text as the edits before it left it) with
the findings it answers, and a PROPOSAL being what gauntlet_classes.py defines. An edit may carry a `touches` tag; it is
never read. `check_file(path, run_dir)` returns None when the file holds, or (reason-code, reason), which makes the run
engine retry the worker. Codes: file-not-readable, bad-keys, bad-type, unsafe-text, inputs-missing, identifier-in-gist,
no-finding, unknown-finding, edit-not-found, edit-ambiguous, edit-no-change, edit-in-owned-section,
edit-breaks-criteria, identifier-in-means, and the proposal codes of gauntlet_classes.py (unknown-criterion,
criterion-has-class, repeated-criterion, bad-class, bad-criterion, unsafe-field).

`sift(run_root, folder, runner=, vault=)` is the sift step's work and the one place that decides where each item goes,
from the edit itself and the reports, never from a tag the drafter wrote. An edit is sent back to the direction stop
when it, applied to the text as the edits before it left it,

    - changes a section the direction owns (problem, objectives, non-goals or decisions),
    - adds or removes a criterion,
    - changes the words of a criterion beyond case, spacing and punctuation (a number, a word), or
    - cites a finding the reports show came from the attacker lens;

and so is every class proposal of the machine-means class (an instrument could observe the check). (An edit in a section
a script owns, Waiting, Human-only approvals or Gauntlet, is refused by the file check instead.) Each item sent back
becomes a design change written in the script's own words: it keeps the number a held change with the same `key` has (so
a change returned again keeps its number) and a new one takes the next number after the highest held; the held file's
current numbers become the returned ones and their settlements are cleared, so the direction stop asks them again. The
outcome is `direction`. With nothing sent back the outcome is `fine` and `fine-set.json` holds what the fine stop shows:
{spec, title, revision, gist, edits, classes}, the classes as gauntlet_classes.resolve returned them. A draft that no
longer holds is `refused` (`reason-code`, `remedy`).

`render_stop` and `page_model` build the fine stop's message and page from that file: the count of edits with the
drafter's one-line gist, the classes block (each stopgap with its gap task, reused or to be created when the review is
accepted; each set-aside with what it waits on; each human-only check in the criterion's own words as it will read once
the qualifier is written, with its one approval line and the wording fingerprint), the choices, and on the page each
edit before and after.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import covers_gate  # noqa: E402
import gauntlet_classes as gc  # noqa: E402
import gauntlet_judge  # noqa: E402
import markdown_section  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
import stop_page  # noqa: E402
from gate_plumbing import Refusal, safe_keeping_paths  # noqa: E402
from slice_render import plain  # noqa: E402

INPUTS_FILE = "fine-inputs.json"
DRAFT_FILE = "fine-draft.json"
SET_FILE = "fine-set.json"
HELD_FILE = gauntlet_judge.HELD_FILE
SETTLEMENTS_FILE = "settlements.json"
JUDGE_INPUTS_FILE = gauntlet_judge.JUDGE_INPUTS_FILE
SECURITY_LENS = gauntlet_judge.SECURITY_LENS
DIRECTION_SECTIONS = ("problem", "objectives", "non-goals", "non goals", "nongoals", "decisions")
OWNED_SECTIONS = ("waiting", "human-only approvals", "gauntlet")
HEAD_NOTICE = "What just happened"
HEAD_PREDECESSOR = "The spec this review retires"
SUPERSEDES_LABEL = "craft/supersedes"
_SPEC_ID = re.compile(r"spec/[A-Za-z0-9._-]+")
MAX_TEXT = 1000
MAX_LONG = 4000
_EDIT_KEYS = {"before", "after", "findings"}
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")
_HEADING = re.compile(r"^ {0,3}(#{1,2})[ \t]+(.*?)[ \t]*#*[ \t]*$")
_IDENTIFIER = re.compile(
    gauntlet_judge._FINDING_IN_TEXT.pattern + "|" + gauntlet_judge._CRITERION_IN_TEXT.pattern, re.I
)
REMEDIES = {
    "file-not-readable": "write fine-draft.json as one JSON object in the attempt folder",
    "bad-keys": "use exactly the keys gist, edits and classes; an edit holds before, after and findings",
    "bad-type": "correct the value the reason names",
    "unsafe-text": "write each text as plain text with no control character and no credential-like text",
    "inputs-missing": "the run holds no readable fine-inputs.json; run the fine pass again",
    "identifier-in-gist": "write the gist in plain words with no finding identifier and no criterion number",
    "identifier-in-means": "write a machine means in plain words with no finding identifier and no criterion number",
    "no-finding": "name at least one finding each edit answers",
    "unknown-finding": "cite only findings the reviewers reported, as <reviewer>:F<n>",
    "edit-not-found": "copy an edit's before text exactly from the spec, as the edits before it left it",
    "edit-ambiguous": "make an edit's before text longer until it occurs exactly once",
    "edit-no-change": "an edit's after text must differ from its before text",
    "edit-in-owned-section": "do not edit Waiting, Human-only approvals or Gauntlet; a script writes them",
    "edit-breaks-criteria": "an edit must leave the criteria readable under one Acceptance Criteria heading",
    "unknown-criterion": "propose a class only for a criterion the spec holds",
    "criterion-has-class": "propose a class only for a criterion with a manual check and no class",
    "repeated-criterion": "propose at most one class for a criterion",
    "bad-class": f"a class is one of {', '.join(gc.CLASSES)}",
    "bad-criterion": "name a proposal's criterion as ACn",
    "unsafe-field": "write each field of a proposal as one plain line, with no *, backtick, leading # or dash",
    "criteria-unreadable": "the spec's criteria cannot be read; run the review again",
    "spec-unreadable": "the spec's classes cannot be read; run the review again",
    "machine-already-settled": "the operator already settled this machine check (see machine_settled in the "
                               "inputs); propose a different class for the criterion",
    "judgement-missing": "the run holds no accepted judgement; run the review again",
    "held-unreadable": "the run's design-changes.json cannot be read; start the review again",
}


_Bad = gauntlet_judge._Bad
_read_json = gauntlet_judge._read_json


def _text(value, where: str, *, limit: int, plain_line: bool) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Bad("bad-type", f"{where} must be a non-empty string")
    if len(value) > limit:
        raise _Bad("bad-type", f"{where} is over {limit} characters")
    if any((ord(c) < 32 and (plain_line or c not in "\n\t")) or ord(c) == 127 for c in value):
        raise _Bad("unsafe-text", f"{where} must hold no control character")
    if safe_keeping_paths(value) != value:
        raise _Bad("unsafe-text", f"{where} must hold no credential-like text")
    return value


# -- the spec's sections and criteria ---------------------------------------------------------------------------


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


def _changed_sections(before: str, after: str) -> list[tuple[str, str]]:
    a, b = sections(before), sections(after)
    empty = ("", "")
    return [(key, (b.get(key) or a[key])[0]) for key in {**a, **b} if a.get(key, empty)[1] != b.get(key, empty)[1]]


def _criteria(body: str) -> list[tuple[str | None, str]]:
    try:
        return covers_gate.parse_criteria_with_text(body)
    except ValueError as unreadable:
        raise _Bad("edit-breaks-criteria", f"the criteria cannot be read: {unreadable}") from None


def _tokens(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return _TOKEN.findall(folded) + [c for c in folded if unicodedata.category(c) in ("Sm", "Sc")]


def _criteria_change(before: str, after: str) -> list[str]:
    """What an edit does to the criteria: any of `criterion-added`, `criterion-removed`, `criterion-words`."""
    a, b = _criteria(before), _criteria(after)
    held_a, held_b = Counter(i for i, _ in a), Counter(i for i, _ in b)
    out = []
    if held_b - held_a:
        out.append("criterion-added")
    if held_a - held_b:
        out.append("criterion-removed")
    words_a, words_b = dict(a), dict(b)
    if any(_tokens(words_a[i]) != _tokens(words_b[i]) for i in words_a.keys() & words_b.keys() if i is not None):
        out.append("criterion-words")
    return out


# -- the file check ----------------------------------------------------------------------------------------------


def _inputs(run_dir) -> tuple[dict, dict[str, str]]:
    if run_dir is None:
        raise _Bad("inputs-missing", "the run directory's fine-inputs.json is needed to check a draft against")
    doc = _read_json(Path(run_dir) / INPUTS_FILE, "inputs-missing")
    if not isinstance(doc.get("body"), str):
        raise _Bad("inputs-missing", "fine-inputs.json holds no spec body")
    judge = _read_json(Path(run_dir) / JUDGE_INPUTS_FILE, "inputs-missing")
    try:
        refs = {f"{r['reviewer']}:{f['id']}": r["reviewer"] for r in judge["reports"] for f in r["findings"]}
    except (KeyError, TypeError):
        raise _Bad("inputs-missing", "judge-inputs.json does not hold the reports") from None
    return doc, refs


def _walk(body: str, raw_edits, refs: dict[str, str]) -> tuple[str, list[dict]]:
    """Apply the edits in order: (the final text, one record per edit with what the edit changed)."""
    if not isinstance(raw_edits, list):
        raise _Bad("bad-type", "edits must be a list")
    text, records = body, []
    for n, edit in enumerate(raw_edits, 1):
        if not isinstance(edit, dict) or not _EDIT_KEYS <= set(edit) <= _EDIT_KEYS | {"touches"}:
            raise _Bad("bad-keys", "an edit is {before, after, findings}")
        before = _text(edit["before"], f"edit {n}'s before", limit=MAX_LONG, plain_line=False)
        after = edit["after"]
        if not isinstance(after, str):
            raise _Bad("bad-type", f"edit {n}'s after must be a string")
        if after:
            _text(after, f"edit {n}'s after", limit=MAX_LONG, plain_line=False)
        cited = edit["findings"]
        if not isinstance(cited, list) or not cited:
            raise _Bad("no-finding", f"edit {n} answers no finding")
        for fid in cited:
            if not isinstance(fid, str) or fid not in refs:
                raise _Bad("unknown-finding", f"edit {n} cites a finding no reviewer reported")
        if before == after:
            raise _Bad("edit-no-change", f"edit {n} changes nothing")
        count = text.count(before)
        if count == 0:
            raise _Bad("edit-not-found", f"edit {n}'s before text is not in the spec")
        if count > 1:
            raise _Bad("edit-ambiguous", f"edit {n}'s before text occurs {count} times in the spec")
        changed = _changed_sections(text, text.replace(before, after, 1))
        if any(key in OWNED_SECTIONS for key, _ in changed):
            raise _Bad("edit-in-owned-section", f"edit {n} is inside a section a script writes")
        updated = text.replace(before, after, 1)
        records.append({"before": before, "after": after, "findings": list(cited), "sections": changed,
                        "criteria": _criteria_change(text, updated),
                        "attacker": any(refs[f] == SECURITY_LENS for f in cited)})
        text = updated
    return text, records


def _validate(path: Path, run_dir) -> dict:
    doc = _read_json(Path(path), "file-not-readable")
    if set(doc) != {"gist", "edits", "classes"}:
        raise _Bad("bad-keys", "fine-draft.json must have exactly the keys gist, edits and classes")
    gist = _text(doc["gist"], "the gist", limit=MAX_TEXT, plain_line=True)
    if _IDENTIFIER.search(gist):
        raise _Bad("identifier-in-gist", "the gist names a finding identifier or a criterion number")
    inputs, refs = _inputs(run_dir)
    final, records = _walk(inputs["body"], doc["edits"], refs)
    _criteria(final)
    try:
        proposals = gc.check_proposals(doc["classes"], final)
    except gc.ProposalError as refused:
        raise _Bad(refused.code, str(refused)) from None
    settled = inputs.get("machine_settled") or {}
    for proposal in proposals:
        if proposal["class"] != "machine-means":
            continue
        if _IDENTIFIER.search(proposal["means"]):
            raise _Bad("identifier-in-means", "a machine means names a finding identifier or a criterion number")
        if proposal["criterion"] in settled:
            raise _Bad("machine-already-settled", f"{proposal['criterion']}'s machine check was settled by the operator")
    return {"gist": gist, "inputs": inputs, "refs": refs, "final": final, "records": records, "proposals": proposals}


def check_file(path: Path, run_dir=None) -> tuple[str, str] | None:
    """None when the fine-draft.json at `path` holds, or (reason-code, reason)."""
    try:
        _validate(Path(path), run_dir)
    except _Bad as bad:
        return bad.code, str(bad)
    return None


# -- the fine worker's input -----------------------------------------------------------------------------------


def prepare(run_root, read, judge_folder) -> tuple[str, dict]:
    """Write fine-inputs.json from the spec as `read` holds it and the judge's accepted attempt `judge_folder`."""
    run_root = Path(run_root)
    try:
        judgement = _read_json(Path(judge_folder) / gauntlet_judge.JUDGEMENT_FILE, "judgement-missing")
        judge = _read_json(run_root / JUDGE_INPUTS_FILE, "inputs-missing")
        behind = {f"{r['reviewer']}:{f['id']}": f for r in judge["reports"] for f in r["findings"]}
        findings = [{"id": p["id"], "severity": behind[p["id"]].get("severity", ""),
                     "text": behind[p["id"]].get("text", "")}
                    for p in judgement["fine"]]
        title = judge["title"]
        criteria = [{"id": i, "text": t} for i, t in gc.eligible(read.body)]
        machine_settled = _machine_settled(run_root)
    except _Bad as bad:
        return "refused", {"reason-code": [bad.code], "remedy": [REMEDIES[bad.code]]}
    except (KeyError, TypeError, gc.ProposalError, ValueError):
        return "refused", {"reason-code": ["inputs-missing"], "remedy": [REMEDIES["inputs-missing"]]}
    path = run_root / INPUTS_FILE
    sp.write_json_atomically(str(path), {"spec": read.name, "title": title, "revision": read.revision,
                                         "body": read.body, "findings": findings, "criteria": criteria,
                                         "machine_settled": machine_settled})
    return "prepared", {"inputs": [str(path)]}


def _predecessor(runner, vault, spec: str) -> dict | None:
    """The spec a `craft/supersedes` label on `spec` names, as {id, title, status}: what accepting would retire, shown
    at the fine stop. None when there is no label, or it does not name another spec (accept refuses such a label)."""
    try:
        sidecar, _, _, _ = sw.read_record(runner, vault, f"spec/{spec}", "spec-not-found")
    except Refusal:
        return None
    label = (sidecar.get("labels") or {}).get(SUPERSEDES_LABEL)
    if not isinstance(label, str) or not _SPEC_ID.fullmatch(label) or label == f"spec/{spec}":
        return None
    try:
        held, _, _, _ = sw.read_record(runner, vault, label, "predecessor-not-found", personal_only=False)
    except Refusal:
        return {"id": label, "title": None, "status": None}
    return {"id": label, "title": held.get("title"), "status": held.get("status")}


def _answer_words(change: dict, settlement: dict) -> str:
    kind = settlement["settlement"]
    if kind == "recommend":
        return f"followed the recommendation: {change['recommendation']}"
    if kind == "option":
        return f"took the option: {change['options'][settlement['option'] - 1]['text']}"
    if kind == "own-words":
        return f"settled it in their own words: {settlement['decision']}"
    return {"accept-risk": "accepted it as a risk", "dispute": "disputed it", "leave": "left it open"}[kind]


def _machine_settled(run_root: Path) -> dict[str, str]:
    """{criterion: the operator's answer} for each machine check a returned design change put to the operator and the
    operator settled, so the drafter does not propose it again."""
    path = run_root / HELD_FILE
    if not path.is_file():
        return {}
    held = _read_json(path, "held-unreadable")
    settle_path = run_root / SETTLEMENTS_FILE
    settlements = _read_json(settle_path, "held-unreadable").get("settlements", {}) if settle_path.is_file() else {}
    found = {}
    for change in held.get("design_changes", []):
        answer = settlements.get(str(change.get("number")))
        if change.get("machine") and answer and answer.get("settlement") in (
                "recommend", "option", "own-words", "accept-risk", "dispute", "leave"):
            found[change["criterion"]] = _answer_words(change, answer)
    return found


# -- the sift ------------------------------------------------------------------------------------------------------


_PHRASES = {
    "criterion-added": "a new criterion",
    "criterion-removed": "a removed criterion",
    "criterion-words": "a change to what a criterion checks",
    "attacker": "an edit that answers a security finding",
}


def _safe_name(name: str) -> str:
    name = " ".join(plain(name).split())
    return name if name and not _IDENTIFIER.search(name) and len(name) <= 80 else "the spec"


def _reasons(record: dict) -> list[str]:
    out = [f"direction:{name}" for key, name in record["sections"] if key in DIRECTION_SECTIONS]
    out += record["criteria"]
    return out + (["attacker"] if record["attacker"] else [])


def _phrase(reason: str) -> str:
    if reason.startswith("direction:"):
        return f"an edit in the {_safe_name(reason.partition(':')[2])} section"
    return _PHRASES[reason]


def _key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode("utf-8")).hexdigest()


def _edit_change(record: dict, reasons: list[str]) -> dict:
    said = "; ".join(dict.fromkeys(_phrase(r) for r in reasons))
    return {
        "heading": f"Decide a drafted edit that reaches the design: {said}", "kind": "decides",
        "does": f"Makes a drafted edit to the spec that is more than a wording matter: {said}.",
        "why": "The fine pass only settles wording, and this edit reaches what the spec decides, "
               "so it is decided here.",
        "options": [{"text": "Make the edit as drafted", "cost": "The spec's direction changes as the edit says",
                     "recommended": True},
                    {"text": "Leave the spec as it is", "cost": "What the edit answered stays open"}],
        "recommendation": "Make the edit as drafted.", "reason": "It answers a finding of the review.",
        "edits": [{"before": record["before"], "after": record["after"]}], "findings": [],
        "source": "fine", "key": _key("edit", record["before"], record["after"]),
    }


_LEAD = re.compile(r"^\s*[-*]?\s*\*\*AC[1-9][0-9]*\.?\*\*\.?\s*")
_TRAIL = re.compile(r"\s*\*Verified by:.*$", re.S)


def _criterion_words(line: str) -> str:
    """The criterion's own sentence, without its number or its verification note; empty when a number remains."""
    words = " ".join(_TRAIL.sub("", _LEAD.sub("", line)).split())
    return "" if _IDENTIFIER.search(words) else words


def _machine_change(proposal: dict, text: str) -> dict:
    return {
        "heading": "Decide whether a manual check should become a machine check", "kind": "decides",
        "does": (f"A machine could observe what the manual check on \"{text}\" looks at: {proposal['means']}."
                 if text else f"A machine could observe what a manual check looks at: {proposal['means']}."),
        "why": "A check an instrument can observe should not stay manual, and which instrument to build is "
               "a design call.",
        "options": [{"text": f"Plan the instrument: {proposal['means']}",
                     "cost": "The criterion is checked by a machine",
                     "recommended": True},
                    {"text": "Keep the manual check", "cost": "The check stays with a person"}],
        "recommendation": "Plan the instrument.", "reason": "A machine check is repeatable and a person's is not.",
        "edits": [], "findings": [], "source": "fine", "machine": True, "criterion": proposal["criterion"],
        "key": _key("machine-means", proposal["criterion"], proposal["means"]),
    }


def _returned_held(run_root: Path, changes: list[dict]) -> list[int]:
    path = run_root / HELD_FILE
    doc = _read_json(path, "held-unreadable")
    try:
        held = {int(c["number"]): c for c in doc["design_changes"]}
    except (KeyError, TypeError, ValueError):
        raise _Bad("held-unreadable", f"{HELD_FILE} does not hold numbered design changes") from None
    by_key = {c["key"]: n for n, c in held.items() if isinstance(c, dict) and "key" in c}
    top = max(held, default=0)
    numbers = []
    for change in changes:
        number = by_key.get(change["key"])
        if number is None:
            top += 1
            number = by_key[change["key"]] = top
        held[number] = {"number": number, **change}
        numbers.append(number)
    sp.write_json_atomically(str(path), {"judgement": doc.get("judgement"), "numbers": sorted(set(numbers)),
                                         "design_changes": [held[n] for n in sorted(held)]})
    return sorted(set(numbers))


def _reopen(run_root: Path, numbers: list[int]) -> None:
    path = run_root / SETTLEMENTS_FILE
    if not path.is_file():
        return
    doc = _read_json(path, "held-unreadable")
    kept = {n: s for n, s in doc.get("settlements", {}).items() if int(n) not in numbers}
    sp.write_json_atomically(str(path), {"settlements": kept})


def _refusal(bad: _Bad) -> tuple[str, dict]:
    return "refused", {"reason-code": [bad.code], "remedy": [REMEDIES.get(bad.code, "run the fine pass again")]}


def sift(run_root, folder, *, runner, vault) -> tuple[str, dict]:
    run_root = Path(run_root)
    try:
        checked = _validate(Path(folder) / DRAFT_FILE, run_root)
        records = [(r, _reasons(r)) for r in checked["records"]]
        back = [_edit_change(r, why) for r, why in records if why]
        texts = {c["id"]: _criterion_words(c["text"]) for c in checked["inputs"].get("criteria", [])}
        back += [_machine_change(p, texts.get(p["criterion"], "")) for p in checked["proposals"]
                 if p["class"] == "machine-means"]
        if back:
            numbers = _returned_held(run_root, back)
            _reopen(run_root, numbers)
            return "direction", {"returned": [str(n) for n in numbers], "design-changes": [str(run_root / HELD_FILE)]}
        inputs, final = checked["inputs"], checked["final"]
        classes = gc.resolve(checked["proposals"], final, runner, vault)
    except _Bad as bad:
        return _refusal(bad)
    except gc.ProposalError as refused:
        return _refusal(_Bad(refused.code, str(refused)))
    edits = [{"before": r["before"], "after": r["after"], "findings": r["findings"],
              "where": ", ".join(_safe_name(name) for _, name in r["sections"])} for r, _ in records]
    path = run_root / SET_FILE
    sp.write_json_atomically(str(path), {"spec": inputs["spec"], "title": inputs["title"],
                                         "revision": inputs["revision"],
                                         "gist": checked["gist"], "edits": edits, "classes": classes,
                                         "supersedes": _predecessor(runner, vault, inputs["spec"])})
    return "fine", {"fine-set": [str(path)], "edits": [str(len(edits))], "classes": [str(len(classes))]}


# -- the stop --------------------------------------------------------------------------------------------------------


def _count_line(gist: str, edits: list) -> str:
    n = len(edits)
    head = "No wording edits." if n == 0 else f"{n} wording edit{'' if n == 1 else 's'}."
    return f"{head} {plain(gist)}"


def _class_lines(classes: list[dict]) -> list[str]:
    out: list[str] = []
    for c in classes:
        kind = c["class"]
        words = plain(c.get("words", ""))
        if kind == "stopgap":
            out += [f"- Stopgap for: {words}", f"  Means: {plain(c['means'])}"]
            if not c.get("checked", True):
                out.append("  Gap task: the live gap tasks could not be looked up, so whether one holds this means "
                           "is checked when you accept")
            elif c.get("task"):
                out.append(f"  Gap task: {plain(c['task'])} (reused)")
            else:
                out.append("  Gap task: a new gap task is created when you accept")
        elif kind == "set-aside":
            out += [f"- Set aside: {words}", f"  Waits on: {plain(c['waits_on'])}"]
        else:
            out += [f"- Human-only: {plain(c['sense'])}", f"  Why no instrument can stand in: {plain(c['why'])}",
                    "  The criterion as it will read:", "  ```",
                    *("  " + ln for ln in plain(c["text"], lines=True).split("\n")),
                    "  ```", f"  To approve this exact wording reply with: {c['approval']}",
                    f"  Wording fingerprint: {c['fingerprint']}"]
    return out


def _choices() -> list[str]:
    return ["- accept: take the edits and the classes as shown (answer kind `approve`)",
            "- your own words: say what to change and the fine pass is drafted again (answer kind `reply`)",
            "- stop: end the run here and change nothing (answer kind `stop`)"]


def _predecessor_lines(supersedes) -> list[str]:
    if not supersedes:
        return []
    if supersedes.get("title") is None:
        shown = f"- {plain(supersedes['id'])}: could not be read, so its title and status are unknown"
    else:
        shown = f"- {plain(supersedes['id'])}: {plain(supersedes['title'])} (status: {plain(supersedes['status'])})"
    return [shown, "  Accepting this review retires it in favour of this spec."]


def render_stop(*, title, spec, gist, edits, classes, notice=(), supersedes=None, **_ignored) -> str:
    out = [f"# Spec review stop: {plain(title)}", "", f"Spec: spec/{plain(spec)}", ""]
    if notice:
        out += [f"## {HEAD_NOTICE}", "", *(plain(n) for n in notice), ""]
    out += ["## The fine pass", "", _count_line(gist, edits), ""]
    if supersedes:
        out += [f"## {HEAD_PREDECESSOR}", "", *_predecessor_lines(supersedes), ""]
    if edits:
        out += ["The page lists every edit before and after.", ""]
    if classes:
        out += ["## Classes", "", *_class_lines(classes), ""]
    out += ["## Your choices", "", *_choices(), ""]
    return "\n".join(out)


def page_model(*, title, spec, gist, edits, classes, notice=(), supersedes=None, **_ignored) -> stop_page.PageModel:
    items = [f"Spec: spec/{plain(spec)}", *([f"{HEAD_NOTICE}:", *(plain(n) for n in notice)] if notice else []),
             _count_line(gist, edits), *(_class_lines(classes) if classes else []),
             *([f"{HEAD_PREDECESSOR}:", *_predecessor_lines(supersedes)] if supersedes else [])]
    shown = tuple(stop_page.DesignEdit(plain(e["before"], lines=True), plain(e["after"], lines=True)) for e in edits)
    return stop_page.PageModel(f"Spec review stop: {plain(title)}", stop_page.Decision(tuple(items), tuple(_choices())),
                               (stop_page.EditsSection("Edits to the spec, before and after", shown),))
