#!/usr/bin/env python3
"""Gauntlet write plan: the confirm stop's message and the exact spec body the write will carry, built by one function.

    build(title=, spec=, changes=, settlements=, body=, revision=, recorded=) -> Plan

`changes` are the design changes of the run's latest numbering (`design-changes.json`), `settlements` what the
operator's readings settled (`settlements.json`, read with `read_settlements`), `body` and `revision` the spec as it
reads now and `recorded` the revision the direction stop recorded when it was shown. The result is a pure function of
those inputs: the same inputs give the same bytes, and a settlement, an edit or either revision changed gives a
different message.

The settlement of a design change is one of: recommend (follow the recommendation), option (take the option the
operator named), own-words (settle in the operator's words, which the decisions list then holds), accept-risk, dispute,
leave (the operator said to leave it open), needs-reason (a pushback that gave no reason) and, for a design change the
answer did not mention, nothing. recommend, option and own-words are the accepted ones: their edits are applied and
shown. An option that is not the recommended one carries none of the change's edits: they are neither applied nor shown, and the
decisions entry names the option taken. A design change with no settlement or a needs-reason one is open and blocks confirmation; leave does not.

The message shows, per design change, what was understood (with the operator's own words quoted) and, for each accepted
design change, the exact before and after of every edit and the exact decisions entry it adds, each in full inside a
fence long enough to hold it, after credential redaction and otherwise unaltered (this is the one stop that shows the
spec's own text, criterion numbers included), then the decisions landings the edits would move. `Plan.body` is the spec
with exactly those edits applied in design-change order (each edit's `before` must occur exactly once in the text as the
earlier edits left it), the landings repointed by decisions_gate's repoint and the new decisions entries added after
the existing ones. It is None, and nothing is confirmable, when the spec changed since the stop was shown, an accepted
design change's edit no longer applies (`unapplied`) or the edits would leave a decision's landing pointing at nothing;
`blocked` says each reason in plain words.

A decision entry is `- **D<n>.** <the operator's words, on one line, credential-redacted, no arrow> -> <landing>`: the
landing is the criteria of the edited spec that hold the design change's edit text, else the `## ` section that holds
it, else `Dropped` with a reason when the design change has no edit.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import decisions_gate  # noqa: E402
import gauntlet_judge  # noqa: E402
import markdown_section  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402
from covers_gate import DuplicateHeadingError  # noqa: E402
from slice_render import plain  # noqa: E402

SETTLEMENTS_FILE = "settlements.json"
ACCEPTED = ("recommend", "option", "own-words")
NEEDS_REASON = "needs-reason"
HEAD_UNDERSTOOD = "What I understood"
HEAD_WRITTEN = "What will be written"
HEAD_MOVES = "Decision landings the edits would move"
HEAD_REASON = "Needs a reason"
HEAD_OPEN = "Still open"
HEAD_BLOCKED = "Nothing can be written yet"
HEAD_NOTICE = "What just happened"
HEAD_CHOICES = "Your choices"
NONE_SETTLED = "None settled in this brainstorm."
_ARROW = "→"
_DECISIONS = "## Decisions"
_REWRITE = re.compile(r"^repoint-rewrite: (\S+) \| ([^|]*) \| ([^|]*) \|", re.M)
_REFUSED = re.compile(r"^repoint-refused: (\S+) \| ([^|]*) \| (.*)$", re.M)
_HEADING = re.compile(r"^## \S.*$")
_NO_EDIT_REASON = "Dropped — settled at the spec review, no spec text carries it"


@dataclass(frozen=True)
class Plan:
    message: str = ""
    body: str | None = None
    open: tuple = ()
    needs_reason: tuple = ()
    blocked: tuple = ()
    unapplied: tuple = ()
    confirmable: bool = False


def read_settlements(run_root) -> dict[int, dict]:
    """The stored settlements by design change number; {} when the run holds none."""
    path = Path(run_root) / SETTLEMENTS_FILE
    if not path.is_file():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {int(n): s for n, s in doc["settlements"].items()}


def _fence(text: str) -> list[str]:
    ticks = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    return [ticks, *text.split("\n"), ticks]


def _redact(text: str) -> str:
    return scrub_credential_shaped(text)


def _unsafe(text: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Cf") and c not in "\n\t" for c in text)


def _wording(words: str) -> str:
    kept = "".join(c for c in _redact(words) if c.isspace() or unicodedata.category(c) not in ("Cc", "Cf"))
    return " ".join(kept.replace(_ARROW, "->").split())


def _decision_words(change: dict, settlement: dict) -> str:
    """What the decisions list holds for an accepted design change: the operator's words, or, for a change that decides
    something the spec left open, the option taken or the recommendation followed. Nothing for a change that revisits
    a settled decision and was followed as recommended, nor for a change the fine pass made itself: its option and
    recommendation are the script's wording, not the operator's."""
    kind = settlement["settlement"]
    if kind == "own-words":
        return settlement["decision"]
    if change.get("kind") != "decides" or change.get("source") == "fine":
        return ""
    if kind == "option":
        return change["options"][settlement["option"] - 1]["text"]
    return change["recommendation"] if kind == "recommend" else ""


def _kind(settlements: dict, number: int) -> str | None:
    return (settlements.get(number) or {}).get("settlement")


def _carried_out(change: dict, settlement: dict) -> dict:
    """The design change as the operator's choice leaves it: an option that is not the one the edits carry out (the
    recommended one) takes the edits away, so nothing is written or shown for them."""
    if settlement["settlement"] != "option":
        return change
    if (change.get("options") or [])[settlement["option"] - 1].get("recommended"):
        return change
    return {**change, "edits": []}


def _apply(body: str, accepted: list[dict]) -> tuple[str, list[int]]:
    edited, unapplied = body, []
    for change in accepted:
        trial = edited
        for edit in change.get("edits") or []:
            before, after = edit["before"], _redact(edit["after"])
            if not before or _unsafe(before + after) or trial.count(before) != 1:
                break
            moved = trial.replace(before, after, 1)
            if any(key in gauntlet_judge.OWNED_SECTIONS for key, _ in gauntlet_judge.changed_sections(trial, moved)):
                break
            trial = moved
        else:
            edited = trial
            continue
        unapplied.append(change["number"])
    return edited, unapplied


def _repoint(original: str, edited: str) -> tuple[str, list[str], list[str]]:
    """(the edited body with decision landings repointed, `D<n>: AC<a> -> AC<b>` moves, problems), by decisions_gate."""
    if original == edited:
        return edited, [], []
    with tempfile.TemporaryDirectory() as tmp:
        files = {name: Path(tmp) / name for name in ("original", "edited", "out")}
        files["original"].write_text(original, encoding="utf-8")
        files["edited"].write_text(edited, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = decisions_gate.main(["repoint", "--original", str(files["original"]),
                                        "--edited", str(files["edited"]), "--out", str(files["out"])])
        if code != 0:
            found = [f"the edits would leave the landing of {m[1]} ({m[2].strip()}) pointing at nothing: "
                     f"{plain(m[3])}" for m in _REFUSED.finditer(err.getvalue())]
            return edited, [], found or ["the decisions list could not be read after the edits"]
        moves = [f"{m[1]}: {m[2].strip()} -> {m[3].strip()}" for m in _REWRITE.finditer(out.getvalue())]
        return files["out"].read_text(encoding="utf-8"), moves, []


def _criteria_holding(body: str, text: str) -> list[str]:
    wanted = " ".join(text.split())
    return [ident for ident, words in decisions_gate._criteria_texts(body).items() if wanted in words]


def _section_holding(body: str, text: str) -> str | None:
    at = body.find(text)
    if at < 0:
        return None
    heading = None
    for line in body[:at].split("\n"):
        if _HEADING.match(line):
            heading = line.strip()
    return heading


def _landing(edited: str, change: dict) -> str:
    targets: list[str] = []
    for edit in change.get("edits") or []:
        after = _redact(edit["after"]).strip()
        if not after:
            continue
        found = _criteria_holding(edited, after) or [h for h in [_section_holding(edited, after)] if h]
        targets += [t for t in found if t not in targets]
    return ", ".join(targets) if targets else _NO_EDIT_REASON


def _add_entries(body: str, entries: list[str]) -> str:
    if not entries:
        return body
    lines, masked = markdown_section.split_body(body)
    located = markdown_section.section_range(lines, masked, _DECISIONS, "duplicate-decisions-heading")
    if located is None:
        return body.rstrip("\n") + f"\n\n{_DECISIONS}\n\n" + "\n".join(entries) + "\n"
    start, end = located
    kept = [i for i in range(start + 1, end) if lines[i].strip() != NONE_SETTLED]
    content = [i for i in kept if lines[i].strip()]
    out = lines[:start + 1]
    if content:
        at = content[-1] + 1
        out += [lines[i] for i in kept if i < at] + entries + [lines[i] for i in kept if i >= at]
    else:
        tail = [lines[i] for i in kept]
        tail = tail[1:] if tail and not tail[0].strip() else tail
        if not tail and end < len(lines):
            tail = [""]
        out += ["", *entries, *tail]
    out += lines[end:]
    return "\n".join(out)


def _understood(change: dict, settlement: dict | None) -> list[str]:
    head = f"{change['number']}. {plain(change['heading'])}"
    kind = (settlement or {}).get("settlement")
    quote = lambda key: f"\"{plain(_redact(settlement[key]))}\"" if settlement.get(key) else ""  # noqa: E731
    if kind == "recommend":
        line = f"You follow the recommendation: {plain(change['recommendation'])}"
    elif kind == "option":
        option = (change.get("options") or [])[settlement["option"] - 1]
        line = f"You take option {settlement['option']}: {plain(option['text'])} (cost: {plain(option['cost'])})"
    elif kind == "own-words":
        line = f"You settle it in your own words: {quote('decision')}"
    elif kind == "accept-risk":
        line = "You accept it as a risk" + (f", saying {quote('reason')}" if settlement.get("reason") else "")
    elif kind == "dispute":
        line = f"You dispute it, saying {quote('reason')}"
    elif kind == "leave":
        line = "You leave it open for now" + (f", saying {quote('reason')}" if settlement.get("reason") else "")
    elif kind == NEEDS_REASON:
        line = "You push back but gave no reason"
    else:
        line = "No answer yet"
    return [head, f"   {line}"]


def build(*, title, spec, changes, settlements, body, revision, recorded, notice=()) -> Plan:
    changes = sorted(changes, key=lambda c: c["number"])
    numbers = [c["number"] for c in changes]
    stale = recorded != revision
    reason_open = tuple(n for n in numbers if _kind(settlements, n) == NEEDS_REASON)
    open_ = tuple(n for n in numbers if _kind(settlements, n) in (None, "none"))
    accepted = [_carried_out(c, settlements[c["number"]]) for c in changes
                if _kind(settlements, c["number"]) in ACCEPTED]
    blocked: list[str] = []
    unapplied: list[int] = []
    moves: list[str] = []
    final: str | None = None
    if stale:
        blocked.append("the spec changed after the stop was shown; stop here and start the review again")
    else:
        edited, unapplied = _apply(body, accepted)
        blocked += [f"the edits of design change {n} no longer apply to the spec as it reads now" for n in unapplied]
        if not unapplied:
            try:
                edited, moves, problems = _repoint(body, edited)
                blocked += problems
                existing = [e.number for e in decisions_gate.parse_decisions(edited) if e.number is not None]
                entries = []
                for change in accepted:
                    n = change["number"]
                    decided = _decision_words(change, settlements[n])
                    if decided:
                        entries.append((change, f"- **D{max(existing, default=0) + 1 + len(entries)}.** "
                                        f"{_wording(decided)} {_ARROW} {_landing(edited, change)}"))
                lines = [e for _, e in entries]
                final = None if blocked else _add_entries(edited, lines)
                shown = {c["number"]: e for c, e in entries}
            except DuplicateHeadingError:
                blocked.append("the spec repeats a heading, so the decisions list cannot be read")
                shown = {}
    if stale or unapplied:
        shown = {}
    out = [f"# Spec review confirmation: {plain(title)}", "", f"Spec: spec/{plain(spec)}",
           f"Spec revision read: {plain(recorded)[:12]}", ""]
    if notice:
        out += [f"## {HEAD_NOTICE}", "", *(plain(n) for n in notice), ""]
    understood: list[str] = []
    for change in changes:
        understood += _understood(change, settlements.get(change["number"]))
    out += [f"## {HEAD_UNDERSTOOD}", "", *understood, ""]
    if reason_open:
        out += [f"## {HEAD_REASON}", "", *(f"{n}. {plain(c['heading'])}" for c in changes for n in [c["number"]]
                                            if n in reason_open),
                "   You pushed back; say why in your own words.", ""]
    if open_:
        out += [f"## {HEAD_OPEN}", "", *(f"{c['number']}. {plain(c['heading'])}" for c in changes
                                         if c["number"] in open_), ""]
    if accepted and not (stale or unapplied):
        shown_lines: list[str] = []
        for change in accepted:
            edits = change.get("edits") or []
            n = change["number"]
            if not edits and n not in shown:
                continue
            shown_lines += [f"### Design change {n}: {plain(change['heading'])}", ""]
            for i, edit in enumerate(edits, 1):
                shown_lines += [f"Edit {i} of {len(edits)}, before:", *_fence(_redact(edit["before"])),
                                f"Edit {i} of {len(edits)}, after:", *_fence(_redact(edit["after"])), ""]
            if n in shown:
                shown_lines += ["Decision entry it adds:", *_fence(shown[n]), ""]
        if shown_lines:
            out += [f"## {HEAD_WRITTEN}", "", *shown_lines]
    if moves:
        out += [f"## {HEAD_MOVES}", "", *(f"- {plain(m)}" for m in moves), ""]
    if blocked:
        out += [f"## {HEAD_BLOCKED}", "", *(f"- {plain(b)}" for b in blocked), ""]
    confirmable = not (open_ or reason_open or blocked)
    choices = [("- confirm: write exactly what is shown above (answer kind `approve`)" if confirmable else
                "- confirm is not offered while a design change is open or nothing can be written")]
    choices += ["- correct: say in your own words what I misread (answer kind `reply`)",
                "- stop: end the run here and change nothing (answer kind `stop`)"]
    out += [f"## {HEAD_CHOICES}", "", *choices, ""]
    return Plan("\n".join(out), final if not blocked else None, tuple(sorted(open_ + reason_open)),
                reason_open, tuple(blocked), tuple(unapplied), confirmable)
