#!/usr/bin/env python3
"""Plan shape: the check a step file runs on the `plan.json` a designer worker writes.

    plan_shape.py FILE       exit 0 when FILE holds, else the reason-code and reason on stderr (exit 1)

`check_file(path)` returns None when the file holds, or (reason-code, reason). Only the shape is judged; nothing
is written. The file is one JSON object of at most MAX_PLAN_BYTES with exactly these keys (all required):

    goal            str   one paragraph, what the plan achieves
    delta_design    str   the design in the plan's own words
    axioms          list[str]   ground truth the plan rests on
    unknowns        list[str]   what is not yet known
    reviewability   str   the size claim
    narrowing       null | str   the cut made to fit the review norms, null when none; else exactly one line,
                                 `dropped AC<n>[, AC<m> ...] — <reason>` (ids separated by `, `, an em dash
                                 between the ids and a non-empty reason); see parse_narrowing
    tasks           non-empty list of objects with exactly the keys
                      title        str   one line of at most 120 characters that is valid_title: it starts with a
                                         letter or digit and holds only letters, digits, spaces and `,.:;()/+_-`, with
                                         no `..` and no credential-like text
                      delivers     str   what the task makes true
                      test_contract str  its FIRST line is `Extends: <the test to extend, or none — why>`
                      files        list[str]   relative paths, none with a `..` segment, a leading `-` or `/`
                      depends_on   list[str]   titles of other tasks in this file; no cycle
                      resolves     list[str]   ids `F<n>` of follow-up entries the run folded into the parent
    decisions       list of {id `D<n>`, question, choice, reasoning}, calls the designer made alone
    questions       list of {id `Q<n>`, question, options: list of {option, cost}, recommendation}, parked
    give_backs      list of {entry `F<n>`, reason}: folded entries handed back to the spec's follow-ups
    prior_art       list of at most MAX_PRIOR_ART {name, what, fit}
    design_doc      null | str   a plain file name ending `.md`, the design doc beside plan.json
    design_doc_repo null | str   the workspace member the design doc is committed in. It names one of the
                                 `members` of the run directory's `plan-inputs.json` exactly when the plan names a
                                 design doc and that list is not empty (the run started at a camp workspace root),
                                 and is null otherwise (bad-design-doc-repo)

Every string is non-empty and carries no control character or credential-like text (a files path is only
checked for control characters). Task titles are unique.
The entries a plan places are the ones listed in the `folded_entries` text of the `plan-inputs.json` in the run
directory the caller names (`check_file(path, run_dir)`); no other directory is searched, so a file a worker leaves
beside its plan is never read. A `delivers` line that opens with a `Resolves` token is refused (bad-delivers): the
task record's reader takes such a line as the task resolving that entry. Each id a task resolves or the plan gives back
must
be one of them, an id is not both resolved and given back, and, once that file is read, every folded entry is
placed (resolved by a task or given back); a plan that places any entry with no such file is refused.

Reason-codes: plan-not-readable, plan-keys, bad-type, unsafe-title, no-extends-line, unknown-dependency,
dependency-cycle, duplicate-title, bad-narrowing, resolve-not-folded, entry-unplaced, entry-placed-twice,
inputs-missing, bad-delivers, bad-id, too-much-prior-art, bad-design-doc, bad-design-doc-repo,
unsafe-path, unsafe-text.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from gate_plumbing import safe, safe_keeping_paths  # noqa: E402

PROG = "plan_shape.py"
MAX_PLAN_BYTES = 256 * 1024
MAX_PRIOR_ART = 3
MAX_TITLE = 120
TITLE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ,.:;()/+_-]*")
_NARROWING = re.compile(r"dropped (AC[1-9][0-9]*(?:, AC[1-9][0-9]*)*) — (\S[^\n\r]*)")
INPUTS_FILE = "plan-inputs.json"
KEYS = (
    "goal", "delta_design", "axioms", "unknowns", "reviewability", "narrowing", "tasks", "decisions", "questions",
    "give_backs", "prior_art", "design_doc", "design_doc_repo",
)
TASK_KEYS = ("title", "delivers", "test_contract", "files", "depends_on", "resolves")
_FOLD_ID = re.compile(r"F[1-9][0-9]*")
_FOLDED_LINE = re.compile(r"^(?:spec/[^#\s]+#)?(F[1-9][0-9]*)\s*$", re.M)
_RESOLVES_OPENING = re.compile(r"^\s*(?:[-*]\s+)*Resolves\b", re.M)
_EXTENDS = re.compile(r"Extends: \S")
_DOC_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.md")


class _Bad(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


def _bad_type(where: str, what: str) -> _Bad:
    return _Bad("bad-type", f"{where} must be {what}")


def _text(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _bad_type(where, "a non-empty string")
    if safe_keeping_paths(value) != value or any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise _Bad("unsafe-text", f"{where} carries a control character or a credential-like string")
    return value


def _list(value, where: str) -> list:
    if not isinstance(value, list):
        raise _bad_type(where, "a list")
    return value


def _exact(value, keys: tuple[str, ...], where: str) -> dict:
    if not isinstance(value, dict):
        raise _bad_type(where, "an object")
    if set(value) != set(keys):
        raise _Bad("plan-keys", f"{where} must have exactly the keys {', '.join(keys)}")
    return value


def _strings(value, where: str) -> list[str]:
    return [_text(v, f"{where} item") for v in _list(value, where)]


def valid_title(value) -> bool:
    """The one rule for a task title (and a `depends_on` name): at most MAX_TITLE characters, starting with a letter or
    digit, holding only letters, digits, spaces and `,.:;()/+_-`, with no `..`, no outer space and no credential-like
    text. A title that passes is safe to hand a command as one argument and to write on one line of a record."""
    return (isinstance(value, str) and len(value) <= MAX_TITLE and TITLE_RE.fullmatch(value) is not None
            and value == value.strip() and ".." not in value and safe(value) == value)


def parse_narrowing(text: str) -> tuple[list[str], str] | None:
    """The dropped criterion ids (sorted by number, once each) and the reason of a narrowing line, or None when the
    line is not exactly `dropped AC<n>[, AC<m> ...] — <reason>` on one line."""
    match = _NARROWING.fullmatch(text)
    if match is None or match.group(2) != match.group(2).strip():
        return None
    ids = sorted(set(match.group(1).split(", ")), key=lambda i: int(i[2:]))
    return ids, match.group(2)


def _title(value) -> str:
    if not valid_title(value):
        raise _Bad(
            "unsafe-title", f"a task title must be at most {MAX_TITLE} characters of the kind valid_title allows"
        )
    return value


def _path(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _bad_type("a files item", "a non-empty string")
    text = value
    if (
        text != text.strip() or any(ord(c) < 32 for c in text) or text.startswith(("-", "/"))
        or ".." in text.split("/") or "\\" in text
    ):
        raise _Bad("unsafe-path", f"a files item {text[:60]!r} must be a relative path with no `..` segment")
    return text


def _ids(items: list, prefix: str, where: str) -> None:
    seen = set()
    for item in items:
        ident = item["id"]
        if not (isinstance(ident, str) and re.fullmatch(rf"{prefix}[1-9][0-9]*", ident)) or ident in seen:
            raise _Bad("bad-id", f"{where} ids must be distinct {prefix}<n> values")
        seen.add(ident)


def _folded_ids(run_dir: Path | None) -> set[str] | None:
    if run_dir is None:
        return None
    inputs = Path(run_dir) / INPUTS_FILE
    try:
        text = json.loads(inputs.read_text(encoding="utf-8")).get("folded_entries", "")
    except (OSError, ValueError, AttributeError):
        return None
    return set(_FOLDED_LINE.findall(text)) if isinstance(text, str) else set()


def workspace_members(run_dir: Path | None) -> list[str]:
    """The `members` list of the run directory's `plan-inputs.json`: the camp workspace members a design doc can be
    committed in, empty when the run did not start at a workspace root or the file has no usable list."""
    if run_dir is None:
        return []
    try:
        members = json.loads((Path(run_dir) / INPUTS_FILE).read_text(encoding="utf-8")).get("members", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [m for m in members if isinstance(m, str)] if isinstance(members, list) else []


def _check_doc_repo(doc: dict, run_dir: Path | None) -> None:
    members = workspace_members(run_dir)
    repo = doc["design_doc_repo"]
    if doc["design_doc"] is not None and members:
        if repo not in members:
            raise _Bad("bad-design-doc-repo", "design_doc_repo must name the workspace member the design doc goes in")
    elif repo is not None:
        raise _Bad("bad-design-doc-repo", "design_doc_repo must be null when no design doc goes in a workspace member")


def _check_placement(resolved: list[str], given: list[str], run_dir: Path | None) -> None:
    if not resolved and not given:
        return
    folded = _folded_ids(run_dir)
    if folded is None:
        raise _Bad("inputs-missing", "the plan places entries but the run holds no readable plan-inputs.json")
    for rid in resolved + given:
        if not _FOLD_ID.fullmatch(rid) or rid not in folded:
            raise _Bad("resolve-not-folded", f"{rid[:20]!r} is not an entry the run folded into the parent")
    if len(set(resolved + given)) != len(resolved + given):
        raise _Bad("entry-placed-twice", "an entry is resolved by more than one task or both resolved and given back")
    unplaced = sorted(folded - set(resolved) - set(given))
    if unplaced:
        raise _Bad("entry-unplaced", f"{', '.join(unplaced)[:60]} folded into the parent but placed nowhere")


def _check_tasks(tasks: list) -> list[str]:
    if not tasks:
        raise _bad_type("tasks", "a non-empty list")
    titles: list[str] = []
    for raw in tasks:
        raw = _exact(raw, TASK_KEYS, "a task")
        title = _title(raw["title"])
        if title in titles:
            raise _Bad("duplicate-title", f"task title {title[:60]!r} is used twice")
        titles.append(title)
    resolved: list[str] = []
    edges = {}
    for raw in tasks:
        if _RESOLVES_OPENING.search(_text(raw["delivers"], "delivers")):
            raise _Bad(
                "bad-delivers", f"the delivers line of {raw['title'][:60]!r} must not open with a Resolves token"
            )
        contract = _text(raw["test_contract"], "test_contract")
        if not _EXTENDS.match(contract):
            raise _Bad("no-extends-line", f"the test contract of {raw['title'][:60]!r} must open with an Extends line")
        for f in _list(raw["files"], "files"):
            _path(f)
        deps = _strings(raw["depends_on"], "depends_on")
        for dep in deps:
            if dep not in titles:
                raise _Bad("unknown-dependency", f"{raw['title'][:60]!r} depends on {dep[:60]!r}, which is no task")
        edges[raw["title"]] = deps
        resolved += _strings(raw["resolves"], "resolves")
    state: dict[str, int] = {}

    def visit(name: str) -> None:
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            raise _Bad("dependency-cycle", f"the depends-on edges loop back to {name[:60]!r}")
        state[name] = 1
        for dep in edges[name]:
            visit(dep)
        state[name] = 2

    for name in edges:
        visit(name)
    return resolved


def _load(path: Path) -> dict:
    try:
        raw = path.read_bytes()
        if len(raw) > MAX_PLAN_BYTES:
            raise ValueError("over the size cap")
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise _Bad("plan-not-readable", "the file is not readable JSON within the size cap") from None
    if not isinstance(doc, dict):
        raise _Bad("plan-not-readable", "the file must hold one JSON object")
    return doc


def _judge(path: Path, run_dir: Path | None) -> None:
    doc = _exact(_load(path), KEYS, "the plan")
    for key in ("goal", "delta_design", "reviewability"):
        _text(doc[key], key)
    _strings(doc["axioms"], "axioms")
    _strings(doc["unknowns"], "unknowns")
    if doc["narrowing"] is not None:
        if parse_narrowing(_text(doc["narrowing"], "narrowing")) is None:
            raise _Bad("bad-narrowing", "narrowing must be one line: `dropped AC<n>[, AC<m> ...] — <reason>`")
    resolved = _check_tasks(_list(doc["tasks"], "tasks"))
    decisions = [
        _exact(d, ("id", "question", "choice", "reasoning"), "a decision") for d in _list(doc["decisions"], "decisions")
    ]
    _ids(decisions, "D", "decisions")
    for d in decisions:
        for key in ("question", "choice", "reasoning"):
            _text(d[key], key)
    questions = [
        _exact(q, ("id", "question", "options", "recommendation"), "a question")
        for q in _list(doc["questions"], "questions")
    ]
    _ids(questions, "Q", "questions")
    for q in questions:
        _text(q["question"], "question")
        _text(q["recommendation"], "recommendation")
        options = _list(q["options"], "options")
        if not options:
            raise _bad_type("options", "a non-empty list")
        for o in options:
            o = _exact(o, ("option", "cost"), "an option")
            _text(o["option"], "option")
            _text(o["cost"], "cost")
    backs = [_exact(g, ("entry", "reason"), "a give-back") for g in _list(doc["give_backs"], "give_backs")]
    for g in backs:
        _text(g["entry"], "entry")
        _text(g["reason"], "reason")
    _check_placement(resolved, [g["entry"] for g in backs], run_dir)
    prior = _list(doc["prior_art"], "prior_art")
    if len(prior) > MAX_PRIOR_ART:
        raise _Bad("too-much-prior-art", f"prior_art holds at most {MAX_PRIOR_ART} candidates")
    for p in prior:
        p = _exact(p, ("name", "what", "fit"), "a prior-art candidate")
        for key in ("name", "what", "fit"):
            _text(p[key], key)
    if doc["design_doc"] is not None and not (
        isinstance(doc["design_doc"], str) and _DOC_NAME.fullmatch(doc["design_doc"])
    ):
        raise _Bad("bad-design-doc", "design_doc must be null or a plain file name ending .md")
    _check_doc_repo(doc, run_dir)


def check_file(path: Path, run_dir: Path | None = None) -> tuple[str, str] | None:
    """None when the plan file holds, or (reason-code, reason). `run_dir` is the run directory whose
    `plan-inputs.json` names the folded entries; without it a plan that places an entry is refused `inputs-missing`."""
    try:
        _judge(Path(path), run_dir)
    except _Bad as bad:
        return bad.code, str(bad)
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(f"usage: {PROG} FILE", file=sys.stderr)
        return 2
    found = check_file(Path(argv[0]))
    if found is None:
        return 0
    print(f"{PROG}: reason-code: {found[0]}", file=sys.stderr)
    print(f"{PROG}: reason: {found[1]}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
