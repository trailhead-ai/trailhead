#!/usr/bin/env python3
"""Gauntlet classes: the class proposals the fine pass makes for a criterion's manual check, and what a script renders
from them.

A criterion whose check is a manual check needs a class before the spec is ready. The fine drafter proposes one per
criterion that has a manual check and no class yet (`eligible`), as one of CLASSES, each with its own fields:

    stopgap        `means`: the instrument that would make the check; a gap task holds it (reused when a live gap task
                   already holds the same means, created when the review is accepted)
    set-aside      `waits_on`: the outside thing the check waits on
    human-only     `sense` and `why`: the sense or act only a person has and why no instrument can stand in
    machine-means  `means`: an instrument could observe the result, so the check should not stay manual; this is no
                   class a criterion can carry and it goes back to the direction stop as a design change

`check_proposals(raw, body)` refuses (ProposalError, a stable `code`) a proposal that is not shaped so (`bad-keys`,
`bad-class`, `bad-criterion`, `unsafe-field`), one for a criterion the spec does not hold (`unknown-criterion`), one for
a criterion that already carries a class (`criterion-has-class`: machine-verified, a stopgap, a human-only class, a
set-aside, or any class a manual check states) and a second one for the same criterion (`repeated-criterion`).

The qualifier written into a criterion is rendered by script from the proposal's fields and nothing else:
`qualifier(proposal, link=None)` is `*Human-only: <sense> — <why>.*` or, for a stopgap given the link of its gap task,
`*Stopgap: <link>.*`, so no drafted prose lands in a criterion. A field must be one plain line: a line break or any
control character, a leading `#` or dash (a heading or a bullet once placed in a spec), a `*` or a backtick (they end or
open spans of the criterion grammar), the gate's own separator (an em dash) in a sense, and an empty field are refused
as `unsafe-field`; a credential-shaped string is redacted (`[redacted]`). `with_qualifier(body, identifier, text)` is
the one edit that writes it: a single insertion right after the criterion's verification trailer, leaving every other
character of the spec as it was (`no-trailer` when the criterion names none). `wording_fingerprint` is
`criterion_gate.fingerprint` of the criterion's text as it will read once its qualifier is written, the value
human_only.py computes on the written spec and the operator's approval is bound to.

`resolve(proposals, body, runner, vault)` is what the fine stop lists: each proposal with the facts it shows. A stopgap
gets `task`, the link of the live gap task whose means is the same (after case-folding and whitespace collapse), or None
when a new one will be created, and `checked`, False when the gap tasks could not be looked up (then `task` is None and
nothing is claimed). A set-aside keeps `waits_on`. A human-only check gets `text` (the criterion as it will read), its
one `approval` line (`approve <id>`, the exact line human_only.py takes) and `fingerprint`. Each carries `words`, the
criterion's own words without its number.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import covers_gate  # noqa: E402
import criterion_gate  # noqa: E402
import gap_task  # noqa: E402
import waiting  # noqa: E402

CLASSES = ("stopgap", "set-aside", "human-only", "machine-means")
FIELDS = {"stopgap": ("means",), "set-aside": ("waits_on",), "human-only": ("sense", "why"),
          "machine-means": ("means",)}
MAX_FIELD = 300
SENSE_SEPARATOR = "—"
_ID = re.compile(r"AC[1-9][0-9]{0,8}")
_TRAILER = re.compile(r"\*\s*Verified\s+by:[^*]+\*", re.I)
_PREFIX = re.compile(r"\A- \*\*AC[1-9][0-9]{0,8}\.?\*\*\s*")
_LEADING = "#-‐‑‒–—―−"


class ProposalError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _field(value, name: str, *, sense: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProposalError("unsafe-field", f"{name} must be a non-empty line of text")
    text = value.strip()
    if len(text) > MAX_FIELD:
        raise ProposalError("unsafe-field", f"{name} is over {MAX_FIELD} characters")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in text):
        raise ProposalError("unsafe-field", f"{name} must be one line with no control character")
    if text[0] in _LEADING:
        raise ProposalError("unsafe-field", f"{name} must not start with # or a dash")
    if "*" in text or "`" in text:
        raise ProposalError("unsafe-field", f"{name} must hold no * and no backtick")
    if sense and SENSE_SEPARATOR in text:
        raise ProposalError("unsafe-field", f"{name} must not hold the separator the sense and the why are split at")
    return criterion_gate.scrub_credential_shaped(text)


def normalize(proposal) -> dict:
    """The proposal with every field checked and redacted; ProposalError when it is not one."""
    if not isinstance(proposal, dict):
        raise ProposalError("bad-keys", "a class proposal is an object")
    kind = proposal.get("class")
    if kind not in CLASSES:
        raise ProposalError("bad-class", f"a class is one of {', '.join(CLASSES)}")
    if set(proposal) != {"criterion", "class", *FIELDS[kind]}:
        raise ProposalError("bad-keys", f"a {kind} proposal holds criterion, class and {', '.join(FIELDS[kind])}")
    if not isinstance(proposal["criterion"], str) or not _ID.fullmatch(proposal["criterion"]):
        raise ProposalError("bad-criterion", "a proposal names its criterion as ACn")
    return {"criterion": proposal["criterion"], "class": kind,
            **{f: _field(proposal[f], f, sense=f == "sense") for f in FIELDS[kind]}}


def qualifier(proposal, link: str | None = None) -> str:
    """The qualifier text for a human-only proposal, or for a stopgap given its gap task's link; nothing else is
    read."""
    fields = normalize(proposal)
    if fields["class"] == "human-only":
        return f"*Human-only: {fields['sense']} {SENSE_SEPARATOR} {fields['why']}.*"
    if fields["class"] == "stopgap" and link is not None:
        return f"*Stopgap: {link}.*"
    raise ProposalError("no-qualifier", "only a human-only proposal, or a stopgap with its gap task, has a qualifier")


def _entries(body: str) -> list[tuple[str | None, str]]:
    try:
        return covers_gate.parse_criteria_with_text(body)
    except (ValueError, covers_gate.DuplicateHeadingError) as unreadable:
        raise ProposalError("criteria-unreadable", f"the spec's criteria could not be read: {unreadable}") from None


def criterion_text(body: str, identifier: str) -> str | None:
    return next((text for ident, text in _entries(body) if ident == identifier), None)


def with_qualifier(body: str, identifier: str, text: str) -> str:
    """`body` with `text` inserted right after the verification trailer of the criterion `identifier`, and nothing else
    changed."""
    held = criterion_text(body, identifier)
    if held is None:
        raise ProposalError("unknown-criterion", f"the spec holds no criterion {identifier}")
    found = list(_TRAILER.finditer(held))
    if len(found) != 1:
        raise ProposalError("no-trailer", f"{identifier} names no single verification trailer to put the qualifier by")
    if body.count(held) != 1:
        raise ProposalError("criterion-ambiguous", f"{identifier}'s text is not found once in the spec")
    end = found[0].end()
    return body.replace(held, held[:end] + " " + text + held[end:], 1)


def wording_fingerprint(body: str, identifier: str, proposal) -> str:
    written = with_qualifier(body, identifier, qualifier(proposal))
    return criterion_gate.fingerprint(criterion_text(written, identifier))


def _classed(body: str) -> set[str]:
    """The criteria that carry a class already: every one the ready gate certifies or finds malformed in a class,
    every one set aside, and every machine-verified one."""
    try:
        result = criterion_gate.certify_ready(body)
    except (waiting.WaitingParseError, covers_gate.DuplicateHeadingError) as unreadable:
        raise ProposalError("spec-unreadable", f"the spec's classes could not be read: {unreadable}") from None
    unclassed = {r.identifier for r in result.refusals if r.code == criterion_gate.READY_NO_CLASS}
    return {i for i, _ in _entries(body) if i is not None} - unclassed


def eligible(body: str) -> list[tuple[str, str]]:
    """(identifier, text) of each criterion whose check is a manual check with no class, in spec order."""
    carrying = _classed(body)
    return [(i, t) for i, t in _entries(body) if i is not None and i not in carrying]


def check_proposals(raw, body: str) -> list[dict]:
    if not isinstance(raw, list):
        raise ProposalError("bad-keys", "classes is a list of proposals")
    texts = {i for i, _ in _entries(body) if i is not None}
    carrying = _classed(body)
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        proposal = normalize(item)
        ident = proposal["criterion"]
        if ident not in texts:
            raise ProposalError("unknown-criterion", f"the spec holds no criterion {ident}")
        if ident in carrying:
            raise ProposalError("criterion-has-class", f"{ident} already carries a class")
        if ident in seen:
            raise ProposalError("repeated-criterion", f"{ident} is proposed a class more than once")
        seen.add(ident)
        out.append(proposal)
    return out


def words_of(body: str, identifier: str) -> str:
    """The criterion's own words, one line, without its number."""
    return _PREFIX.sub("", " ".join((criterion_text(body, identifier) or "").split()))


def _live_tasks(runner, vault: str):
    try:
        return gap_task.live_gap_tasks(vault, runner), True
    except gap_task.Refused:
        return [], False
    except Exception:
        return [], False


def resolve(proposals: list[dict], body: str, runner, vault: str) -> list[dict]:
    """Each proposal with the facts the fine stop lists (see the module doc)."""
    live, checked = _live_tasks(runner, vault) if any(p["class"] == "stopgap" for p in proposals) else ([], True)
    out = []
    for proposal in proposals:
        ident = proposal["criterion"]
        shown = {**proposal, "words": words_of(body, ident)}
        if proposal["class"] == "stopgap":
            wanted = gap_task.normalize_means(proposal["means"])
            match = next((t for t in live if gap_task.normalize_means(t.means) == wanted), None)
            shown.update(task=match.link if match else None, checked=checked)
        elif proposal["class"] == "human-only":
            written = with_qualifier(body, ident, qualifier(proposal))
            shown.update(text=criterion_text(written, ident), approval=f"approve {ident}",
                         fingerprint=criterion_gate.fingerprint(criterion_text(written, ident)))
        out.append(shown)
    return out
