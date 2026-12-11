#!/usr/bin/env python3
"""Plan write: applies the plan a designer worker wrote to the records.

    plan_write.py --parent P --plan FILE --dir DIR --run RUNID --repo R [--revised-entries N,M]

`P` is the slice parent's task name, bare or `task/<name>`. `FILE` is the designer's `plan.json` (the shape
plan_shape.py checks); the run's step adapter finds it through the run's own log and never takes a path from a
worker. `DIR` is the run directory: it holds `plan-inputs.json` and `plan-base.json` (written when the inputs were
gathered, see `snapshot_parent`) and receives the intent log (`write-intent.jsonl`). `RUNID` is the run's id
(events.RUNID_RE): each child task and decision record this script creates carries the label `craft/plan-run=<RUNID>`,
so a re-run adopts what this run already created. `R` is where the run started: the repository the plan builds in, or a
camp workspace root, which is not a repository. The design doc's repository is `R` itself, or, at a workspace root,
the member `R/<design_doc_repo>` the plan names.

`--revised-entries` names the change-history entries of the run's `adapted-criteria.json` the plan was revised for (an
accepted readapt round was given them); it defaults to none. Immediately before the first write the file is read again,
and an entry it holds that the option does not name ends the write `criteria-adapted`, so an adapt that landed while
the checks ran is never written over.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr
`plan_write.py: reason-code: ...`) is a script that could not run or a failure after a write began; the message then
says how many writes had landed, and a re-run resumes.

    written   `parent: task/<name>` and one `write: <kind> | <record> | <detail>` line per write this run made (none
              when a re-run finds everything already landed).
    stale     `changed: <what>` and a `remedy:`, nothing written: the parent's revision is neither the one recorded
              when the inputs were gathered, nor one the intent log shows this run produced, nor one the run's
              `adapted-revisions.json` (a JSON list of revision strings, ADAPTED_FILE) names.
    criteria-adapted  `reason-code:` and `remedy:`, nothing written: an adapt changed the spec's criteria for an entry
              the plan was not revised for.
    refused   `reason-code:` and `remedy:`, nothing written: unsafe-plan-field, plan-not-readable, the shape
              check's own codes, inputs-missing, no-preparation, inputs-mismatch, already-planned,
              bad-narrowing, narrowing-not-on-coverage, narrowing-drops-everything, covers-refused (or the covers
              gate's own code), entry-not-folded-here, design-doc-missing, design-doc-no-repository,
              design-doc-default-unknown, design-doc-on-default-branch.

Every worker-written field that reaches a command or a path is checked before the first write, and one failing value
refuses the whole plan `unsafe-plan-field`: a task title and each `depends_on` name pass plan_shape.valid_title (the
one title rule, which check_file applies at the design step too); each `files` entry matches
`[A-Za-z0-9._/-]+`, is relative, has no `..` segment and no leading `-`, and resolves inside the repository; each
`resolves` id and each give-back `entry` is `F<n>`; `design_doc_repo`, when set, is one of the workspace members
`R` holds (plan_prepare.workspace_members); `design_doc` is a plain `*.md` file name that resolves inside the design
doc's repository (below) under DESIGN_DIR. The shape check then judges the rest of the file.

The writes, in this order, each skipped when it has already landed:

    plan-marks      the labels `craft/plan-awaiting-approval`, `craft/plan-council-pending` and
                    `craft/plan-write-run=<RUNID>` on the parent, in one update, before anything else is written: a
                    write that stops partway is never
                    taken for a finished plan, and approval stays refused until the council's record step clears the
                    pending mark.
    parent-body     the parent's body, written once against the revision just read: every line of it stays as it was
                    (the value claim, `**Covers:**`, `**Partially covers:**`, `**Folds:**`, `## Enumerated states` and
                    every `## Unattended run` block) except the lines a narrowing or a give-back changes, followed by
                    a `## Plan` section and the template's `## Flow-out` checklist.
    create-child    one task per plan task, status `ready`, parent set, `--depends-on` its dependencies' records, in an
                    order that creates a task after what it depends on. A task's body is `**Delivers:**` (one line),
                    one `Resolves spec/<spec>#F<n>` line per folded entry the task resolves, `**Test contract:**` and
                    `**Files:**`. In the contract, a heading or `**Label:**` line that the record readers' masker
                    (covers_gate._mask_fenced_lines) leaves visible is escaped with a leading backslash, so it cannot
                    forge a field or a section; a line inside a fence or comment, as that masker reads it, is kept
                    as written. A contract that ends inside a fence or comment is refused (above).
    reopen-entry    one per give-back: the entry goes from `folded into` the parent back to `open`, through
    found_work.py
                    `entry`, with the give-back's reason (cut to followups.REASON_MAX characters).
    prior-art       one `decision` record per prior-art candidate (title `<capability>: <candidate>` with only letters,
                    digits, spaces, `.` and `-` kept), labelled `craft/prior-art=<slug>`, and
    prior-art-links each related to the others.
    design-doc-label  `craft/design-doc=docs/design/<file>` on the parent, when the plan names a design doc, or
                    `craft/design-doc=<member>/docs/design/<file>` when it is committed in a workspace member: the
                    path relative to `R` (read_doc_label reads it back).
    design-doc-commit the file, credential-scrubbed, written to `docs/design/<file>` in the design doc's repository and
                    committed alone there (`git -C <doc repo> add --` then `commit --only -- <path>`) on that
                    repository's current branch, which must not be its default branch. The default is the one
                    origin's HEAD names; when origin exists but its HEAD is unset, or HEAD is detached, the default
                    cannot be told and the write refuses
                    `design-doc-default-unknown`; with no origin the defaults are `main`, `master` and a valid
                    `init.defaultBranch`. The commit is signed or not as the repository's git configuration says. The
                    path may not be, or run through, a symlink (`design-doc-target-symlink`), and may not already be a
                    tracked file this run did not write (`design-doc-path-taken`; the intent log shows a resumed run's
                    own doc).
    write-done      the label `craft/plan-write-run` removed, after every other write has landed. The two other marks
                    stay: only the council's record step clears the pending one.

Narrowing. `narrowing` reads `dropped AC<n>[, AC<m> ...] — <reason>`, the one form plan_shape.parse_narrowing reads
(check_file refuses any other at the design step, `bad-narrowing`). The dropped ids must be on the parent's
`**Covers:**` or `**Partially covers:**` line as the plan's inputs froze them less the ids the run's
`adapted-criteria.json` says the spec lost since, at least one id must stay, and the reduced lists are certified
with covers_gate.py against the spec before anything is written. The ids come off the lines they were on (a
line left with no ids goes), and one line,
`**Narrowed:** dropped AC<n>, … — <reason>`, is written after the coverage lines.

The `## Plan` section is single-line labelled blocks: `**Goal:**`, `**Delta design:**` and `**Reviewability:**` lines
(each the plan's text on one line), then `**Given Axioms (ground truth this plan rests on):**` with one `- <axiom>`
line each, `**Known Unknowns:**` with one `- [ ] <unknown>` line each, and two blocks `read_plan_calls` reads back:

    **Calls made alone:**
    - D<n>. <question> | choice: <choice> | reasoning: <reasoning>
    **Parked questions:**
    - Q<n>. <question> | option: <option> | cost: <cost> | option: <option> | cost: <cost> | recommendation: <text>

and, when the plan gives entries back, `**Given back:**` with one `- F<n>. <reason>` line each (read_given_back reads
it, and a revision adds its own give-backs to it).

Each field is one line (white space collapsed, credential-scrubbed) in which every `|` is written as `/`, so splitting
a line on ` | ` recovers its fields exactly. A block with no entries is left out.

Replay. Before each write an `intent` line goes to the intent log (the write's key, which carries a digest of the plan
file, and the parent's revision before), and after it a `done` line (the revision after). A re-run accepts the parent
revisions the log shows this run produced, closes an `intent` with no `done` when the write's own state check shows it
landed, and adopts the children and decision records this run's label finds, so a kill between writes resumes with
no duplicate record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_gather  # noqa: E402
import events  # noqa: E402
import followup_gather as gather  # noqa: E402
import followups  # noqa: E402
import found_work  # noqa: E402
import markdown_section  # noqa: E402
import plan_prepare  # noqa: E402
import plan_shape  # noqa: E402
import slice_create  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from covers_gate import _COMMONMARK_LINE_RE, _mask_fenced_lines  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe, safe_keeping_paths  # noqa: E402
from observation_gate import _ends_inside_masked_region  # noqa: E402
from slice_create import IntentLog, Write  # noqa: E402

PROG = "plan_write.py"
INTENT_FILE = "write-intent.jsonl"
BASE_FILE = "plan-base.json"
ADAPTED_FILE = "adapted-revisions.json"
ADAPTED_CRITERIA_FILE = "adapted-criteria.json"
RUN_LABEL = "craft/plan-run"
PRIOR_ART_LABEL = "craft/prior-art"
DESIGN_LABEL = "craft/design-doc"
AWAITING_LABEL = plan_prepare.AWAITING_LABEL
PENDING_LABEL = plan_prepare.PENDING_LABEL
WRITING_LABEL = plan_prepare.WRITING_LABEL
DESIGN_DIR = "docs/design"
PLAN_HEADING = "## Plan"
TEMPLATE_PATH = _SCRIPT_DIR.parent / "templates" / "plan.md"
MAX_DOC_BYTES = 256 * 1024
MAX_NARROWING_REASON = 500
_FILE_RE = re.compile(r"[A-Za-z0-9._/-]+")
_FOLD_RE = re.compile(r"F[1-9][0-9]*")
_DOC_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.md")
_TASK_RE = re.compile(r"task/([A-Za-z0-9._/-]+)")
_DECISION_RE = re.compile(r"decision/([A-Za-z0-9._/-]+)")
_AC_RE = re.compile(r"AC[1-9][0-9]*")
_FOLD_REF_RE = re.compile(r"^spec/([^#\s]+)#(F[1-9][0-9]*)$")
_LABEL_LINE_RE = re.compile(r"^\*\*([^*\n:]+):\*\*[ \t]*(.*)$")
GIVEN_BACK_LABEL = "Given back"
_GIVEN_BACK_LINE_RE = re.compile(r"^- (F[1-9][0-9]*)\. (.*)$")
_BLOCK_LINE_RE = re.compile(r"^- ([DQ][1-9][0-9]*)\. (.*)$")
_STRUCTURE_RE = re.compile(r"^\s{0,3}(?:#{1,6}(?:[ \t]|$)|\*\*[^*\n]+:\*\*)")
_REMEDIES = {
    "unsafe-plan-field": (
        "the designer's plan holds a value that cannot be used in a command or a path, or a test contract that "
        "leaves a code fence or an HTML comment open (close it); design again"
    ),
    "inputs-missing": "the run holds no plan-inputs.json; run the gather step again",
    "adapted-revisions-unreadable": (
        "the run's adapted-revisions.json is not a JSON list of revision strings; repair it"
    ),
    "adapted-criteria-unreadable": (
        "the run's adapted-criteria.json is not the file the adapt writes ({entries, criteria: {before, after}}); "
        "repair it or run /craft:adapt again"
    ),
    "criteria-adapted": (
        "an adapt changed the spec's criteria and the plan was not revised for it; run the plan step again"
    ),
    "no-preparation": "the run recorded no parent revision when the inputs were gathered; run the gather step again",
    "already-planned": "the parent already holds a plan this run did not write; continue with execute",
    "bad-narrowing": "write the narrowing as `dropped AC<n>, … — <reason>`",
    "narrowing-not-on-coverage": "a narrowing may drop only criteria the parent covers or partly covers",
    "narrowing-drops-everything": "a narrowing must leave at least one criterion on the parent",
    "covers-refused": "the criteria that would stay are not all the spec's; design again from the spec as it is now",
    "entry-not-folded-here": "give back only entries folded into this parent; design again",
    "design-doc-missing": "the design step's attempt left no readable design doc; design again",
    "design-doc-no-repository": "the target repository is not a git work tree",
    "design-doc-default-unknown": (
        "run `git remote set-head origin --auto` in the target repository (a detached HEAD: switch to a branch) "
        "and run this step again"
    ),
    "design-doc-on-default-branch": (
        "move the work to a branch that is not the repository's default and run this step again"
    ),
}
_DEFAULT_REMEDY = "correct what the code names, then run the step again"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


class _Wrote(Exception):
    """A write began, so a refusal after it is a failure, not a clean refusal. `landed` is how many writes finished."""

    def __init__(self, refusal: Refusal, landed: int):
        super().__init__(refusal)
        self.refusal, self.landed = refusal, landed


@dataclass
class Outcome:
    name: str
    lines: list[str]


def _refused(r: Refusal) -> Outcome:
    return Outcome("refused", refused_lines(r))


def refused_lines(r: Refusal) -> list[str]:
    return [f"reason-code: {r.reason_code}", f"remedy: {_REMEDIES.get(r.reason_code, _DEFAULT_REMEDY)}"]


def refused_fields(r: Refusal) -> dict[str, list[str]]:
    """The `reason-code` and `remedy` fields a step result stores for a refusal, as the write's own refusal prints."""
    return {"reason-code": [r.reason_code], "remedy": [_REMEDIES.get(r.reason_code, _DEFAULT_REMEDY)]}


# --- the parent ----------------------------------------------------------------


@dataclass(frozen=True)
class ParentRead:
    vault: str
    sidecar: dict
    body: str
    revision: str


def _read_parent(runner, name: str) -> ParentRead:
    found = []
    try:
        for vault in gather.list_vaults(runner):
            sidecar = gather._show(runner, vault, f"task/{name}")
            if sidecar is not None and sidecar.get("kind") == "task":
                found.append(vault)
    except gather.GatherError as err:
        raise sw.refusal_from(err)
    if len(found) != 1:
        raise Refusal(f"task/{name} is held by {len(found)} vaults", "parent-not-found", 1)
    return _read_in(runner, found[0], name)


def _read_in(runner, vault: str, name: str) -> ParentRead:
    sidecar, body, revision, layer = sw.read_record(
        runner, vault, f"task/{name}", "parent-not-found", personal_only=False
    )
    return ParentRead(vault, sidecar, checklist_gather._unescape(body) if layer == "shared" else body, revision)


def snapshot_parent(runner, parent: str, out_dir) -> None:
    """Record the parent's revision in `DIR/plan-base.json`: the revision the plan is designed from."""
    name = parent.removeprefix("task/")
    sw.check_names(name)
    read = _read_parent(runner, name)
    sp.write_json_atomically(str(Path(out_dir) / BASE_FILE), {"parent": name, "revision": read.revision})


def _read_run_file(run_dir: Path, name: str, code: str) -> dict:
    try:
        doc = json.loads((run_dir / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refusal(f"the run directory holds no readable {name}", code, 1) from None
    if not isinstance(doc, dict):
        raise Refusal(f"{name} is not a JSON object", code, 1)
    return doc


# --- the plan file ---------------------------------------------------------------


def _strings(value) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _in_repo(repo: Path, relative: str) -> bool:
    return (repo / relative).resolve().is_relative_to(repo.resolve())


def _check_fields(doc: dict, repo: Path) -> None:
    """Refuse `unsafe-plan-field` on any string the plan hands a command or a path that is not safe to. Values of
    another type are left to the shape check."""

    def bad(what: str) -> Refusal:
        return Refusal(f"{what} is not safe to use in a command or a path", "unsafe-plan-field", 1)

    for task in (t for t in doc.get("tasks", []) if isinstance(t, dict)) if isinstance(doc.get("tasks"), list) else ():
        if isinstance(task.get("title"), str) and not plan_shape.valid_title(task["title"]):
            raise bad("a task title")
        if not all(plan_shape.valid_title(dep) for dep in _strings(task.get("depends_on"))):
            raise bad("a depends-on name")
        for path in _strings(task.get("files")):
            ok = (_FILE_RE.fullmatch(path) and not path.startswith(("-", "/")) and ".." not in path.split("/")
                  and _in_repo(repo, path))
            if not ok:
                raise bad("a files entry")
        if not all(_FOLD_RE.fullmatch(r) for r in _strings(task.get("resolves"))):
            raise bad("a resolves id")
        contract = task.get("test_contract")
        if isinstance(contract, str) and _ends_inside_masked_region(_contract_lines(contract)):
            title = task["title"] if isinstance(task.get("title"), str) else "(untitled)"
            raise Refusal(f"the test contract of task {title!r} leaves a code fence or an HTML comment open; "
                          "close it", "unsafe-plan-field", 1)
    backs = doc.get("give_backs")
    for back in backs if isinstance(backs, list) else ():
        if isinstance(back, dict) and isinstance(back.get("entry"), str) and not _FOLD_RE.fullmatch(back["entry"]):
            raise bad("a give-back entry")
    member = doc.get("design_doc_repo")
    if member is not None and member not in plan_prepare.workspace_members(str(repo)):
        raise bad("the design doc's repository")
    root = repo / member if isinstance(member, str) else repo
    name = doc.get("design_doc")
    if isinstance(name, str) and not (_DOC_RE.fullmatch(name) and ".." not in name
                                      and _in_repo(root, f"{DESIGN_DIR}/{name}")):
        raise bad("the design doc name")


def _load_plan(path: Path) -> tuple[dict, bytes]:
    try:
        raw = path.read_bytes()
        if len(raw) > plan_shape.MAX_PLAN_BYTES:
            raise ValueError
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise Refusal("the plan file is not readable JSON within the size cap", "plan-not-readable", 1) from None
    if not isinstance(doc, dict):
        raise Refusal("the plan file must hold one JSON object", "plan-not-readable", 1)
    return doc, raw


# --- the text the records carry ---------------------------------------------------


def _one(text: str) -> str:
    return safe_keeping_paths(" ".join(text.split()))


def _call_text(text: str) -> str:
    return _one(text).replace("|", "/")


def _plain(text: str, limit: int) -> str:
    return " ".join(re.sub(r"[^A-Za-z0-9 .-]", "", text).split())[:limit].strip(" .-")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")


def _contract_lines(text: str) -> list[str]:
    return [safe_keeping_paths(line) for line in _COMMONMARK_LINE_RE.split(text)]


def _contract_text(text: str) -> str:
    """The test contract as the record holds it: a heading or label-shaped line the readers' masker leaves visible
    is escaped; a line inside a fence or comment, as the same masker reads it, is left as written."""
    lines = _contract_lines(text)
    masked = _mask_fenced_lines(lines)
    return "\n".join(line if hidden or not _STRUCTURE_RE.match(line) else "\\" + line.lstrip()
                     for line, hidden in zip(lines, masked))


def _child_body(task: dict, spec: str) -> str:
    resolves = "".join(f"\nResolves spec/{spec}#{entry}" for entry in task["resolves"])
    files = ", ".join(task["files"]) or "none"
    return (f"**Delivers:** {_one(task['delivers'])}{resolves}\n\n**Test contract:**\n\n"
            f"{_contract_text(task['test_contract'])}\n\n**Files:** {safe_keeping_paths(files)}\n")


def _plan_content(plan: dict) -> str:
    parts = [f"**Goal:** {_one(plan['goal'])}", f"**Delta design:** {_one(plan['delta_design'])}",
             f"**Reviewability:** {_one(plan['reviewability'])}"]
    if plan["axioms"]:
        parts.append("**Given Axioms (ground truth this plan rests on):**\n"
                     + "\n".join(f"- {_one(a)}" for a in plan["axioms"]))
    if plan["unknowns"]:
        parts.append("**Known Unknowns:**\n" + "\n".join(f"- [ ] {_one(u)}" for u in plan["unknowns"]))
    if plan["decisions"]:
        parts.append("**Calls made alone:**\n" + "\n".join(
            f"- {d['id']}. {_call_text(d['question'])} | choice: {_call_text(d['choice'])} | "
            f"reasoning: {_call_text(d['reasoning'])}" for d in plan["decisions"]))
    if plan["questions"]:
        parts.append("**Parked questions:**\n" + "\n".join(
            f"- {q['id']}. {_call_text(q['question'])} | "
            + " | ".join(f"option: {_call_text(o['option'])} | cost: {_call_text(o['cost'])}" for o in q["options"])
            + f" | recommendation: {_call_text(q['recommendation'])}" for q in plan["questions"]))
    if plan["give_backs"]:
        backs = sorted(plan["give_backs"], key=lambda b: int(b["entry"][1:]))
        parts.append(f"**{GIVEN_BACK_LABEL}:**\n" + "\n".join(
            f"- {b['entry']}. {_clip_reason(b['reason'])}" for b in backs))
    return "\n\n".join(parts)


def read_given_back(body: str) -> list[dict]:
    """The `**Given back:**` block of the parent's `## Plan` section: each follow-up entry the plan handed back to
    the spec, at the design or at a revision, as `{entry, reason}` in entry order."""
    found = [_GIVEN_BACK_LINE_RE.match(line) for line in block_lines(body, GIVEN_BACK_LABEL)]
    return [{"entry": m.group(1), "reason": m.group(2)} for m in found if m]


def _flow_out() -> str:
    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    start = re.search(r"^## Flow-out[ \t]*$", text, re.MULTILINE)
    if start is None:
        raise Refusal("the plan template has no Flow-out section", "template-unreadable", 2)
    end = re.search(r"^## ", text[start.end():], re.MULTILINE)
    return (text[start.start(): start.end() + end.start()] if end else text[start.start():]).rstrip("\n")


def _parts(rest: str) -> list[tuple[str, str]]:
    out = []
    for part in rest.split(" | "):
        label, _, value = part.partition(": ")
        out.append((label, value))
    return out


def block_lines(body: str, label: str) -> list[str]:
    """The `- ` lines of the `**<label>:**` block of the body's `## Plan` section."""
    lines, inside = [], False
    for line in sp._section_text(body, PLAN_HEADING).split("\n"):
        heading = _LABEL_LINE_RE.match(line)
        if heading:
            inside = heading.group(1) == label
        elif inside and line.startswith("- "):
            lines.append(line)
    return lines


def block_entries(body: str, label: str, form: re.Pattern) -> dict[str, str]:
    """{id: text} of the lines of the `**<label>:**` block that `form` matches (group 1 the id, group 2 the text)."""
    found = (form.match(line) for line in block_lines(body, label))
    return {m.group(1): m.group(2).strip() for m in found if m}


def read_plan_calls(body: str) -> tuple[list[dict], list[dict]]:
    """The calls made alone and the parked questions of a parent body's `## Plan` section, in the shapes plan.json
    holds them (`{id, question, choice, reasoning}` and `{id, question, options: [{option, cost}], recommendation}`),
    with each field as `parent-body` wrote it."""
    block, decisions, questions = None, [], []
    for line in sp._section_text(body, PLAN_HEADING).split("\n"):
        label = _LABEL_LINE_RE.match(line)
        if label:
            block = {"Calls made alone": "D", "Parked questions": "Q"}.get(label.group(1))
            continue
        entry = _BLOCK_LINE_RE.match(line)
        if not entry or entry.group(1)[0] != block:
            continue
        question, _, rest = entry.group(2).partition(" | ")
        fields = _parts(rest)
        if block == "D":
            values = dict(fields)
            decisions.append({"id": entry.group(1), "question": question, "choice": values.get("choice", ""),
                              "reasoning": values.get("reasoning", "")})
        else:
            options = [{"option": o[1], "cost": c[1]} for o, c in zip(fields[0:-1:2], fields[1:-1:2])]
            questions.append({"id": entry.group(1), "question": question, "options": options,
                              "recommendation": fields[-1][1] if fields else ""})
    return decisions, questions


# --- the parent body ---------------------------------------------------------------


def _field_span(lines: list[str], masked: list[bool], label: str) -> tuple[int, int] | None:
    start_re = re.compile(rf"^\*\*{re.escape(label)}:\*\*")
    for i, line in enumerate(lines):
        if masked[i] or not start_re.match(line):
            continue
        end = i + 1
        while end < len(lines) and lines[end].strip() and (masked[end] or not sp._LABEL_END_RE.match(lines[end])):
            end += 1
        return i, end
    return None


def _set_field(lines: list[str], masked: list[bool], label: str, value: str | None) -> None:
    span = _field_span(lines, masked, label)
    if span is None:
        return
    start, end = span
    if value is not None:
        lines[start:end], masked[start:end] = [f"**{label}:** {value}"], [False]
        return
    if end < len(lines) and not lines[end].strip():
        end += 1
    del lines[start:end], masked[start:end]


@dataclass(frozen=True)
class Narrowing:
    dropped: list[str]
    reason: str
    covers: list[str]
    partial: list[str]

    @property
    def line(self) -> str:
        return f"dropped {', '.join(self.dropped)} — {self.reason}"


def _narrowing(text: str, covers: list[str], partial: list[str]) -> Narrowing:
    parsed = plan_shape.parse_narrowing(text)
    if parsed is None:
        raise Refusal("the narrowing is not in the form plan_shape.parse_narrowing reads", "bad-narrowing", 1)
    dropped, reason_text = parsed
    if not set(dropped) <= set(covers) | set(partial):
        raise Refusal("the narrowing drops a criterion the parent does not cover", "narrowing-not-on-coverage", 1)
    kept, kept_partial = [c for c in covers if c not in dropped], [c for c in partial if c not in dropped]
    if not kept and not kept_partial:
        raise Refusal("the narrowing leaves no criterion on the parent", "narrowing-drops-everything", 1)
    reason = _one(reason_text).replace("**", "")[:MAX_NARROWING_REASON].strip()
    return Narrowing(dropped, reason or "no reason given", kept, kept_partial)


def scope_lines(body: str, narrowing: Narrowing | None, given_back: dict[str, str], spec: str) -> str:
    """`body` with a narrowing and give-backs applied to the lines they change: the coverage lines lose the dropped
    ids, the `**Narrowed:**` line is written (in place when the parent already holds one) and the `**Folds:**` line
    loses the entries given back."""
    if narrowing is None and not given_back:
        return body
    lines, masked = markdown_section.split_body(body)
    if narrowing is not None:
        _set_field(lines, masked, "Covers", ", ".join(narrowing.covers) or None)
        _set_field(lines, masked, "Partially covers", ", ".join(narrowing.partial) or None)
        if _field_span(lines, masked, "Narrowed") is not None:
            _set_field(lines, masked, "Narrowed", narrowing.line)
        else:
            anchor = max((s[1] for s in (_field_span(lines, masked, k) for k in ("Covers", "Partially covers")) if s),
                         default=None)
            if anchor is None:
                raise Refusal("the parent has no coverage line to narrow", "narrowing-not-on-coverage", 1)
            lines[anchor:anchor] = ["", f"**Narrowed:** {narrowing.line}"]
            masked[anchor:anchor] = [False, False]
    if given_back:
        refs = [r.strip() for r in (sp._field(body, "Folds") or "").split(",") if r.strip()]
        kept = [r for r in refs if not ((m := _FOLD_REF_RE.match(r)) and m.group(1) == spec
                                       and m.group(2) in given_back)]
        _set_field(lines, masked, "Folds", ", ".join(kept) or None)
    return "\n".join(lines)


def render_parent_body(body: str, ctx: Ctx) -> str:
    """`body` with the narrowing and the give-backs applied to the lines they change, and the plan sections after it."""
    body = scope_lines(body, ctx.narrowing, ctx.given_back, ctx.spec)
    sep = "" if body.endswith("\n\n") else "\n" if body.endswith("\n") else "\n\n"
    return f"{body}{sep}{PLAN_HEADING}\n\n{ctx.content}\n\n{_flow_out()}\n"


# --- the context ---------------------------------------------------------------------


@dataclass
class Ctx:
    runner: Callable
    name: str
    run: str
    spec: str
    repo: Path
    vault: str
    plan: dict
    plan_path: Path
    digest: str
    inputs: dict
    base_revision: str
    given_back: dict[str, str]
    narrowing: Narrowing | None
    content: str
    git: Callable
    children: dict[str, str] = field(default_factory=dict)
    decisions: dict[str, str] = field(default_factory=dict)

    @property
    def parent_id(self) -> str:
        return f"task/{self.name}"

    @property
    def doc_path(self) -> str | None:
        """The design doc's path inside the repository it is committed in (`doc_root`)."""
        return f"{DESIGN_DIR}/{self.plan['design_doc']}" if self.plan["design_doc"] else None

    @property
    def doc_root(self) -> Path:
        """The repository the design doc is committed in: the workspace member the plan names when the run started
        at a camp workspace root, else the repository the run started in."""
        member = self.plan.get("design_doc_repo")
        return self.repo / member if member else self.repo

    @property
    def doc_label(self) -> str | None:
        """The `craft/design-doc` label's value: the doc's path relative to where the run started."""
        member, path = self.plan.get("design_doc_repo"), self.doc_path
        return f"{member}/{path}" if member and path else path

    def need_doc_path(self) -> str:
        path = self.doc_path
        if path is None:
            raise Refusal("the plan names no design doc", "design-doc-missing", 1)
        return path

    def parent(self) -> ParentRead:
        return _read_in(self.runner, self.vault, self.name)

    def labels(self) -> dict:
        return gather._labels(self.parent().sidecar)


def _revisions(ctx: Ctx, record_ids: list[str]) -> dict[str, str]:
    out = {}
    for record_id in record_ids:
        try:
            out[record_id] = sw.read_record(ctx.runner, ctx.vault, record_id, "record-not-found", personal_only=False)[
                2
            ]
        except Refusal:
            continue
    return out


def _create(ctx: Ctx, argv: list[str], body: str, shape: re.Pattern, what: str) -> str:
    done = sw.write_record(ctx.runner, argv, body)
    first = done.stdout.splitlines()[0].strip() if done is not None and done.returncode == 0 and done.stdout else ""
    match = shape.fullmatch(first)
    if match is None or not gather._shape_ok(match.group(1)):
        raise Refusal(f"lore could not create the {what}", "create-failed", 2)
    return match.group(1)


def write_labels(runner, vault: str, record_id: str, labels: dict[str, str]) -> None:
    """Set every label of `labels` in one metadata-only update; refuses `parent-write-failed` (exit 2)."""
    change = [arg for key, value in labels.items() for arg in ("--label", f"{key}={value}")]
    done = _metadata_write(runner, ["record", "update", record_id, "--vault", vault, *change])
    if done is None or done.returncode != 0:
        raise Refusal(f"lore could not set the labels of {record_id}", "parent-write-failed", 2)


def _metadata_write(runner, argv: list[str]):
    """A `record update` that changes labels or links only: no body on stdin, so lore keeps the body as it is."""
    try:
        return runner(argv, stdin=None)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def write_label(runner, vault: str, record_id: str, key: str, value: str | None) -> None:
    """Set the label `key` of `record_id` to `value`, or clear it when `value` is None, with a metadata-only update;
    refuses `parent-write-failed` (exit 2) when lore could not."""
    change = ["--label", f"{key}={value}"] if value is not None else ["--unset-label", key]
    done = _metadata_write(runner, ["record", "update", record_id, "--vault", vault, *change])
    if done is None or done.returncode != 0:
        verb = "set" if value is not None else "clear"
        raise Refusal(f"lore could not {verb} the {key} label of {record_id}", "parent-write-failed", 2)


# --- the writes -----------------------------------------------------------------------


def _plan_landed(ctx: Ctx) -> bool:
    return sp._section_text(ctx.parent().body, PLAN_HEADING) == ctx.content


def write_parent(ctx: Ctx, render: Callable[[str], str]) -> None:
    """Write `render(body)` over the parent at the revision just read. A failed write whose plan section already reads
    `ctx.content` has landed; otherwise a moved revision refuses `stale-parent` and anything else
    `parent-write-failed` (both exit 2)."""
    read = ctx.parent()
    argv = sw.update_argv(ctx.parent_id, ctx.vault, read.revision)
    done = sw.write_record(ctx.runner, argv, render(read.body))
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        if _plan_landed(ctx):
            return
        if sw.revision_changed(ctx.runner, ctx.vault, ctx.parent_id, read.revision, "parent-not-found"):
            raise Refusal(f"{ctx.parent_id} changed after it was read", "stale-parent", 2)
        raise Refusal(f"lore could not write {ctx.parent_id}", "parent-write-failed", 2)


def _apply_child(ctx: Ctx, task: dict) -> None:
    argv = ["record", "create", "--kind", "task", f"--title={task['title']}", "--status", "ready", "--vault", ctx.vault,
            "--parent", ctx.name, "--label", f"{RUN_LABEL}={ctx.run}"]
    for dep in task["depends_on"]:
        argv += ["--depends-on", ctx.children[dep]]
    ctx.children[task["title"]] = _create(ctx, argv, _child_body(task, ctx.spec), _TASK_RE, "child task")


def _apply_reopen(ctx: Ctx, entry: str, reason: str) -> None:
    doc = {"transition": "reopen", "parent": ctx.parent_id, "spec": f"spec/{ctx.spec}", "entries": [entry],
           "reason": reason}
    slice_create._script("found_work.py", found_work.main, ["entry", "--session", "plan", "--vault", ctx.vault],
                         stdin=json.dumps(doc), runner=ctx.runner)


def _entry_open(ctx: Ctx, entry: str) -> bool:
    try:
        found = {e.id: e for e in followups.parse_followups(sp.read_spec(ctx.runner, ctx.spec, ctx.vault).body)}
    except (followups.FollowupsError, Refusal):
        return False
    return entry in found and found[entry].status_kind == "open"


def _decision_title(ctx: Ctx, candidate: dict) -> str:
    return f"{_plain(ctx.inputs['title'], 80) or 'Prior art'}: {_plain(candidate['name'], 60) or 'candidate'}"


def _decision_body(ctx: Ctx, candidate: dict) -> str:
    return (f"**Capability:** {_one(ctx.inputs['title'])}\n**Candidate:** {_one(candidate['name'])}\n"
            f"**What it does:** {_one(candidate['what'])}\n**Fit:** {_one(candidate['fit'])}\n"
            f"**Considered for:** {ctx.parent_id}\n")


def _apply_decision(ctx: Ctx, candidate: dict) -> None:
    title = _decision_title(ctx, candidate)
    argv = ["record", "create", "--kind", "decision", f"--title={title}", "--vault", ctx.vault,
            "--label", f"{PRIOR_ART_LABEL}={_slug(ctx.name)}", "--label", f"{RUN_LABEL}={ctx.run}"]
    ctx.decisions[title] = _create(ctx, argv, _decision_body(ctx, candidate), _DECISION_RE, "decision record")


def _siblings(ctx: Ctx, name: str) -> list[str]:
    return [n for n in ctx.decisions.values() if n != name]


def _linked(ctx: Ctx, name: str) -> bool:
    related = ctx.runner(["record", "show", "--json", "--vault", ctx.vault, f"decision/{name}"])
    try:
        held = json.loads(related.stdout)["sidecar"].get("related", {}).get("decision", [])
    except (ValueError, KeyError, AttributeError):
        return False
    return set(_siblings(ctx, name)) <= set(held)


def read_doc_label(label) -> tuple[str | None, str | None]:
    """(design_doc, design_doc_repo) of a `craft/design-doc` label value (Ctx.doc_label): `docs/design/<file>`, or
    `<member>/docs/design/<file>` for a doc committed in a workspace member. No label is (None, None)."""
    if not isinstance(label, str) or not label:
        return None, None
    head, sep, name = label.partition(f"{DESIGN_DIR}/")
    member = head.removesuffix("/") if sep else ""
    return (name if sep else label) or None, member or None


def _apply_links(ctx: Ctx) -> None:
    for name in ctx.decisions.values():
        if _linked(ctx, name):
            continue
        argv = ["record", "update", f"decision/{name}", "--vault", ctx.vault]
        for sibling in _siblings(ctx, name):
            argv += ["--related", f"decision={sibling}"]
        done = _metadata_write(ctx.runner, argv)
        if done is None or done.returncode != 0:
            raise Refusal(f"lore could not link decision/{name}", "decision-write-failed", 2)


def _doc_text(ctx: Ctx) -> str:
    source = ctx.plan_path.parent / ctx.plan["design_doc"]
    try:
        if source.is_symlink() or not source.is_file() or source.stat().st_size > MAX_DOC_BYTES:
            raise ValueError
        return safe(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refusal("the design step's attempt left no readable design doc", "design-doc-missing", 1) from None


def _git(repo: Path, args: list[str]) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, timeout=60)
    except (subprocess.TimeoutExpired, OSError):
        return subprocess.CompletedProcess(args, 124, "", "git unavailable")


def _check_branch(ctx: Ctx) -> None:
    if ctx.git(ctx.doc_root, ["rev-parse", "--is-inside-work-tree"]).stdout.strip() != "true":
        raise Refusal("the target repository is not a git work tree", "design-doc-no-repository", 1)
    branch = ctx.git(ctx.doc_root, ["branch", "--show-current"]).stdout.strip()
    if not branch:
        raise Refusal("the target repository is on a detached HEAD, so there is no branch to judge",
                      "design-doc-default-unknown", 1)
    head = ctx.git(ctx.doc_root, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    if head.returncode == 0 and head.stdout.strip():
        defaults = {head.stdout.strip().removeprefix("origin/")}
    elif "origin" in ctx.git(ctx.doc_root, ["remote"]).stdout.split():
        raise Refusal("origin is set but its HEAD is not, so the default branch cannot be told",
                      "design-doc-default-unknown", 1)
    else:
        defaults = {"main", "master"}
        configured = ctx.git(ctx.doc_root, ["config", "--get", "init.defaultBranch"]).stdout.strip()
        if configured and ctx.git(ctx.doc_root, ["check-ref-format", "--branch", configured]).returncode == 0:
            defaults.add(configured)
    if branch in defaults:
        raise Refusal(f"the design doc would land on the default branch {branch}", "design-doc-on-default-branch", 1)


def _doc_landed(ctx: Ctx) -> bool:
    path = ctx.need_doc_path()
    target = ctx.doc_root / path
    if ctx.git(ctx.doc_root, ["ls-files", "--error-unmatch", "--", path]).returncode != 0:
        return False
    if ctx.git(ctx.doc_root, ["diff", "--quiet", "HEAD", "--", path]).returncode != 0:
        return False
    try:
        return target.read_text(encoding="utf-8") == _doc_text(ctx)
    except (OSError, Refusal):
        return False


def _check_doc_target(ctx: Ctx, log: IntentLog) -> None:
    """Refuse a design doc path that is, or sits under, a symlink, or that a tracked file this run did not write
    already holds. The run wrote it when the intent log shows an intent for the doc commit."""
    path = ctx.need_doc_path()
    here = ctx.doc_root
    for part in Path(path).parts:
        here = here / part
        if here.is_symlink():
            raise Refusal("the design doc's path is, or runs through, a symlink", "design-doc-target-symlink", 1)
    tracked = ctx.git(ctx.doc_root, ["ls-files", "--error-unmatch", "--", path]).returncode == 0
    if tracked and not any(e["event"] == "intent" and e["key"] == f"{ctx.digest}:design-doc-commit"
                           for e in log.events):
        raise Refusal("a tracked file this run did not write already holds the design doc's path",
                      "design-doc-path-taken", 1)


def _apply_doc_commit(ctx: Ctx) -> None:
    path = ctx.need_doc_path()
    target = ctx.doc_root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_doc_text(ctx), encoding="utf-8")
    message = f"docs({ctx.doc_root.resolve().name}): design doc for {ctx.name}"
    for args in (["add", "--", path], ["commit", "--only", "-m", message, "--", path]):
        done = ctx.git(ctx.doc_root, args)
        if done.returncode != 0:
            raise Refusal(f"git {args[0]} of the design doc failed", "design-doc-commit-failed", 2)


def _order(tasks: list[dict]) -> list[dict]:
    ordered: list[dict] = []
    remaining = list(tasks)
    while remaining:
        ready = next(t for t in remaining if all(d in {o["title"] for o in ordered} for d in t["depends_on"]))
        ordered.append(ready)
        remaining.remove(ready)
    return ordered


def reopen_writes(ctx: Ctx) -> list[Write]:
    """One `reopen-entry` write per give-back of `ctx`: the entry goes back to open on the spec with its reason."""
    return [Write(
        f"{ctx.digest}:reopen-entry:{entry}", "reopen-entry", f"spec/{ctx.spec}",
        lambda entry=entry, reason=reason: f"{entry} returns to open: {reason}",
        lambda: [f"spec/{ctx.spec}"], lambda entry=entry, reason=reason: _apply_reopen(ctx, entry, reason),
        pending=lambda entry=entry: not _entry_open(ctx, entry), landed=lambda entry=entry: _entry_open(ctx, entry),
    ) for entry, reason in ctx.given_back.items()]


def build_writes(ctx: Ctx) -> list[Write]:
    plan, key, parent = ctx.plan, ctx.digest, [ctx.parent_id]
    marked = lambda: ctx.labels().get(WRITING_LABEL) == ctx.run  # noqa: E731
    writes = [Write(
        f"{key}:plan-marks", "plan-marks", ctx.parent_id,
        lambda: f"{AWAITING_LABEL} and {PENDING_LABEL} are set before the plan is written", lambda: parent,
        lambda: write_labels(ctx.runner, ctx.vault, ctx.parent_id,
                             {AWAITING_LABEL: "", PENDING_LABEL: "", WRITING_LABEL: ctx.run}),
        pending=lambda: not _plan_landed(ctx) and not marked(), landed=marked,
    ), Write(
        f"{key}:parent-body", "parent-body", ctx.parent_id,
        lambda: "the plan sections" + (f", narrowed to {', '.join(ctx.narrowing.covers + ctx.narrowing.partial)}"
                                       if ctx.narrowing else ""),
        lambda: parent, lambda: write_parent(ctx, lambda body: render_parent_body(body, ctx)),
        pending=lambda: not _plan_landed(ctx), landed=lambda: _plan_landed(ctx),
    )]
    for task in _order(plan["tasks"]):
        title = task["title"]
        writes.append(
            Write(
                f"{key}:create-child:{title}",
                "create-child",
                "task/<new>",
                lambda task=task: f"{task['title']}; depends on {', '.join(task['depends_on']) or 'nothing'}",
                lambda: parent,
                lambda task=task: _apply_child(ctx, task),
                pending=lambda title=title: title not in ctx.children,
                landed=lambda title=title: title in ctx.children,
            )
        )
    writes += reopen_writes(ctx)
    titles = [_decision_title(ctx, c) for c in plan["prior_art"]]
    for candidate, title in zip(plan["prior_art"], titles):
        writes.append(Write(
            f"{key}:prior-art:{title}", "prior-art", "decision/<new>", lambda title=title: title,
            lambda: parent, lambda candidate=candidate: _apply_decision(ctx, candidate),
            pending=lambda title=title: title not in ctx.decisions, landed=lambda title=title: title in ctx.decisions,
        ))
    if len(titles) > 1:
        writes.append(Write(
            f"{key}:prior-art-links", "prior-art-links", "decision/<new>", lambda: "the candidates' records relate",
            lambda: parent, lambda: _apply_links(ctx),
            pending=lambda: not all(_linked(ctx, n) for n in ctx.decisions.values()),
            landed=lambda: all(_linked(ctx, n) for n in ctx.decisions.values()),
        ))
    doc_path = ctx.doc_label
    if doc_path:
        labelled = lambda: ctx.labels().get(DESIGN_LABEL) == doc_path  # noqa: E731
        writes.append(Write(
            f"{key}:design-doc-label", "design-doc-label", ctx.parent_id, lambda: f"{DESIGN_LABEL}={doc_path}",
            lambda: parent, lambda: write_label(ctx.runner, ctx.vault, ctx.parent_id, DESIGN_LABEL, doc_path),
            pending=lambda: not labelled(), landed=labelled,
        ))
        writes.append(Write(
            f"{key}:design-doc-commit", "design-doc-commit", doc_path, lambda: "committed alone",
            lambda: parent, lambda: _apply_doc_commit(ctx), pending=lambda: not _doc_landed(ctx),
            landed=lambda: _doc_landed(ctx),
        ))
    finished = lambda: WRITING_LABEL not in ctx.labels()  # noqa: E731
    writes.append(Write(
        f"{key}:write-done", "write-done", ctx.parent_id, lambda: f"{WRITING_LABEL} is cleared",
        lambda: parent, lambda: write_label(ctx.runner, ctx.vault, ctx.parent_id, WRITING_LABEL, None),
        pending=lambda: not finished(), landed=finished,
    ))
    return writes


# --- adopting what an earlier pass of this run wrote ------------------------------------


def _adopt(ctx: Ctx) -> None:
    titles = {t["title"] for t in ctx.plan["tasks"]}
    try:
        names = [n for n, _ in found_work._children_of(ctx.runner, ctx.vault, ctx.name)]
    except found_work.Refusal as r:
        raise Refusal("the task list could not be read", r.reason_code, 2) from None
    wanted = {_decision_title(ctx, c) for c in ctx.plan["prior_art"]}
    for name in names:
        sidecar = gather._show(ctx.runner, ctx.vault, f"task/{name}") or {}
        if gather._labels(sidecar).get(RUN_LABEL) == ctx.run and sidecar.get("title") in titles:
            ctx.children[sidecar["title"]] = name
    if not wanted:
        return
    vault_dir = sp._vault_dir(ctx.runner, ctx.vault)
    doc = gather._call_json(ctx.runner, ["search", f"kind:decision label.craft.plan-run:{ctx.run}", "--json", "--limit",
                                         gather.SEARCH_LIMIT])
    for hit in doc.get("hits", []) if isinstance(doc, dict) else []:
        hit_id = hit.get("id", "") if isinstance(hit, dict) else ""
        name = hit_id[len(vault_dir) + len("/decision/"):] if hit_id.startswith(f"{vault_dir}/decision/") else ""
        sidecar = gather._show(ctx.runner, ctx.vault, f"decision/{name}") if gather._shape_ok(name) else None
        if sidecar and gather._labels(sidecar).get(RUN_LABEL) == ctx.run and sidecar.get("title") in wanted:
            ctx.decisions[sidecar["title"]] = name


# --- validation ----------------------------------------------------------------------------


def _inputs(run_dir: Path, name: str) -> dict:
    inputs = _read_run_file(run_dir, plan_prepare.INPUTS_FILE, "inputs-missing")
    if inputs.get("parent") != name:
        raise Refusal("plan-inputs.json is for another parent", "inputs-mismatch", 1)
    spec = inputs.get("spec")
    ids_ok = all(isinstance(inputs.get(k), list) and all(isinstance(i, str) and _AC_RE.fullmatch(i) for i in inputs[k])
                 for k in ("covers", "partial_covers"))
    if not (isinstance(spec, str) and gather._shape_ok(spec) and ids_ok and isinstance(inputs.get("title"), str)):
        raise Refusal("plan-inputs.json is not usable", "inputs-mismatch", 1)
    return inputs


def _check_entries(ctx: Ctx) -> None:
    try:
        found = {e.id: e for e in followups.parse_followups(sp.read_spec(ctx.runner, ctx.spec, ctx.vault).body)}
    except (followups.FollowupsError, followups.DuplicateHeadingError):
        raise Refusal("the spec's follow-ups cannot be read", "entry-not-folded-here", 1) from None
    for entry in ctx.given_back:
        e = found.get(entry)
        if e is None or not (e.status_kind == "folded" and e.status_detail == ctx.parent_id):
            raise Refusal(f"{entry} is not folded into this parent", "entry-not-folded-here", 1)


def read_adapted_revisions(run_dir: Path) -> list[str]:
    """The parent revisions the run's adapt writes produced, in order: the JSON list of strings in `ADAPTED_FILE`.
    A run directory without the file holds none; a file that is not such a list refuses
    `adapted-revisions-unreadable`."""
    try:
        text = (run_dir / ADAPTED_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError:
        raise Refusal(f"{ADAPTED_FILE} cannot be read", "adapted-revisions-unreadable", 1) from None
    try:
        doc = json.loads(text)
    except ValueError:
        raise Refusal(f"{ADAPTED_FILE} is not JSON", "adapted-revisions-unreadable", 1) from None
    if not (isinstance(doc, list) and all(isinstance(r, str) and r for r in doc)):
        raise Refusal(f"{ADAPTED_FILE} is not a list of revisions", "adapted-revisions-unreadable", 1)
    return doc


def _words_map(value) -> bool:
    return isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())


def read_adapted_criteria(run_dir: Path) -> dict | None:
    """The criteria the run's adapt writes changed: `{"entries": [sorted ints], "criteria": {"before": {id: words},
    "after": {id: words}}}` from `ADAPTED_CRITERIA_FILE`. A run directory without the file gets None; a file that is
    not that shape refuses `adapted-criteria-unreadable`, never reads as empty."""
    try:
        text = (run_dir / ADAPTED_CRITERIA_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        raise Refusal(f"{ADAPTED_CRITERIA_FILE} cannot be read", "adapted-criteria-unreadable", 1) from None
    try:
        doc = json.loads(text)
    except ValueError:
        raise Refusal(f"{ADAPTED_CRITERIA_FILE} is not JSON", "adapted-criteria-unreadable", 1) from None
    entries = doc.get("entries") if isinstance(doc, dict) else None
    criteria = doc.get("criteria") if isinstance(doc, dict) else None
    if not (
        isinstance(entries, list) and entries
        and all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in entries)
        and isinstance(criteria, dict) and _words_map(criteria.get("before")) and _words_map(criteria.get("after"))
    ):
        raise Refusal(f"{ADAPTED_CRITERIA_FILE} is not the file an adapt writes", "adapted-criteria-unreadable", 1)
    return {"entries": sorted(set(entries)), "criteria": {"before": criteria["before"], "after": criteria["after"]}}


def _removed_by_adapt(run_dir: Path) -> set[str]:
    """The criterion ids the run's adapt writes took off the spec, which the parent no longer covers: the ids of
    `before` that `after` does not hold. The narrowing is checked against the covers the inputs froze less these."""
    held = read_adapted_criteria(run_dir)
    return set(held["criteria"]["before"]) - set(held["criteria"]["after"]) if held else set()


def _revised_entries(args) -> set[int]:
    return {int(n) for n in re.findall(r"[0-9]+", getattr(args, "revised_entries", "") or "")}


def _unrevised_entries(run_dir: Path, revised: set[int]) -> list[int]:
    """The entries of the run's `adapted-criteria.json`, read now, that `revised` does not hold."""
    held = read_adapted_criteria(run_dir)
    return [n for n in held["entries"] if n not in revised] if held else []


def _stale(ctx: Ctx, log: IntentLog) -> list[str]:
    accepted = {ctx.base_revision, *log.revisions_after(ctx.parent_id), *read_adapted_revisions(log.path.parent)}
    return [] if ctx.parent().revision in accepted else ["the parent changed after the plan's inputs were gathered"]


def _settle(ctx: Ctx, writes: list[Write], log: IntentLog) -> None:
    by_key = {w.key: w for w in writes}
    for event in log.dangling():
        write = by_key.get(event["key"])
        if write is not None and write.landed is not None and write.landed():
            log.done(write.key, write.kind, _revisions(ctx, write.records()))


def checked_args(args) -> tuple[str, Path, Path, Path, dict, bytes]:
    """(parent name, run dir, repo, plan path, plan, the plan file's bytes) of the `--parent`, `--run`, `--dir`,
    `--repo` and `--plan` arguments, each checked, and the plan's fields and shape checked."""
    name = args.parent.removeprefix("task/")
    sw.check_names(name)
    if not events.RUNID_RE.fullmatch(args.run):
        raise Refusal("--run must be a run id", "invalid-arguments", 2)
    run_dir, repo = Path(args.dir), Path(args.repo)
    if not run_dir.is_dir() or not repo.is_dir():
        raise Refusal("--dir and --repo must be existing directories", "invalid-arguments", 2)
    plan_path = Path(args.plan)
    plan, raw = _load_plan(plan_path)
    _check_fields(plan, repo)
    found = plan_shape.check_file(plan_path, run_dir)
    if found is not None:
        raise Refusal(found[1], found[0], 1)
    return name, run_dir, repo, plan_path, plan, raw


def apply_writes(ctx: Ctx, writes: list[Write], log: IntentLog) -> list[Write]:
    """Apply each write still pending, an `intent` line before and a `done` line after; the writes made. A refusal
    once writing has begun is raised as `_Wrote`."""
    made: list[Write] = []
    try:
        for w in writes:
            if w.pending is not None and not w.pending():
                continue
            log.intent(w.key, w.kind, _revisions(ctx, w.records()))
            w.apply()
            made.append(w)
            log.done(w.key, w.kind, _revisions(ctx, w.records()))
    except Refusal as r:
        raise _Wrote(r, len(made))
    return made


def _run(args, runner, git: Callable) -> Outcome:
    name, run_dir, repo, plan_path, plan, raw = checked_args(args)
    inputs = _inputs(run_dir, name)
    base = _read_run_file(run_dir, BASE_FILE, "no-preparation")
    if base.get("parent") != name or not isinstance(base.get("revision"), str):
        raise Refusal("plan-base.json is not usable", "no-preparation", 1)
    parent = _read_parent(runner, name)
    spec = inputs["spec"]
    removed = _removed_by_adapt(run_dir)
    narrowing = (_narrowing(plan["narrowing"], [c for c in inputs["covers"] if c not in removed],
                            [c for c in inputs["partial_covers"] if c not in removed])
                 if plan["narrowing"] is not None else None)
    ctx = Ctx(
        runner, name, args.run, spec, repo, parent.vault, plan, plan_path, hashlib.sha256(raw).hexdigest()[:12], inputs,
        base["revision"], {b["entry"]: _clip_reason(b["reason"]) for b in plan["give_backs"]}, narrowing,
        _plan_content(plan), git,
    )
    log = IntentLog(run_dir / INTENT_FILE)
    writes = build_writes(ctx)
    _adopt(ctx)
    _settle(ctx, writes, log)
    changes = _stale(ctx, log)
    if changes:
        return Outcome("stale", [f"changed: {c}" for c in changes] + ["remedy: gather the inputs and design again"])
    landed = _plan_landed(ctx)
    if not landed and sp._section_text(ctx.parent().body, PLAN_HEADING) != "" or (
            not landed and plan_prepare._has_plan_sections(ctx.parent().body)):
        raise Refusal("the parent already holds a plan this run did not write", "already-planned", 1)
    if not landed:
        _check_entries(ctx)
    if narrowing is not None and not landed:
        slice_create._certify(sp.read_spec(runner, spec, parent.vault).body, narrowing.covers, narrowing.partial, [])
    if ctx.doc_path and not _doc_landed(ctx):
        _doc_text(ctx)
        _check_branch(ctx)
        _check_doc_target(ctx, log)
    unrevised = _unrevised_entries(run_dir, _revised_entries(args))
    if unrevised:
        refusal = Refusal(
            f"entries {unrevised} of the adapted criteria have not been revised for", "criteria-adapted", 1
        )
        return Outcome("criteria-adapted", refused_lines(refusal))
    made = apply_writes(ctx, writes, log)
    return Outcome("written", [f"parent: {ctx.parent_id}"] + [f"write: {w.line()}" for w in made])


def _clip_reason(reason: str) -> str:
    return _one(reason)[: followups.REASON_MAX]


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=(__doc__ or "").splitlines()[0])
    for flag in ("--parent", "--plan", "--dir", "--run", "--repo"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--revised-entries", default="")
    return ap.parse_args(argv)


def run_main(prog: str, run: Callable[[], Outcome], refused: Callable[[Refusal], Outcome]) -> int:
    """The command line of a script that writes through an intent log: `run()`'s outcome on stdout, exit 0. A refusal
    is the outcome `refused(r)`, except a bad argument, a bad name, an unreadable intent log or unsafe output, which
    exit 2 like a refusal once writing has begun (`_Wrote`, whose stderr also says how many writes had landed)."""
    try:
        try:
            outcome = run()
        except Refusal as r:
            if r.reason_code in ("invalid-arguments", "invalid-name", "intent-log-unreadable", "unsafe-output"):
                raise
            outcome = refused(r)
    except _Wrote as wrote:
        print(f"{prog}: written: {wrote.landed} write(s) landed before this refusal; a re-run resumes", file=sys.stderr)
        emit_refusal(prog, wrote.refusal)
        return 2
    except Refusal as r:
        emit_refusal(prog, r)
        return 2
    except Exception:
        print(f"{prog}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome.name}")
    for line in outcome.lines:
        print(line)
    return 0


def main(argv: list[str], runner=None, git=None) -> int:
    return run_main(PROG, lambda: _run(_parse(argv), runner or gather.lore_runner, git or _git), _refused)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
