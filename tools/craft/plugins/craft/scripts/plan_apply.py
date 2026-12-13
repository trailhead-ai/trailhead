#!/usr/bin/env python3
"""Plan apply: applies the revision a reviser worker wrote to the plan, and says whether the council must review it.

    plan_apply.py --parent P --plan FILE --revision FILE --reply FILE --kind K --dir DIR --run RUNID --repo R

`P` is the slice parent's task name, bare or `task/<name>`. `FILE` after `--plan` is the reviser's revised `plan.json`
(the shape plan_shape.py checks) and `FILE` after `--revision` its `revision.json`; the run's step adapter finds both
through the run's own log and never takes a path from a worker. `--reply` is the operator's stored reply (the grammar
of plan_reply.py), which the adapter checked against the hash the log recorded, and `K` is the answer kind it came
with (`reply`, the only one). `DIR` is the run directory: it holds `plan-inputs.json` and `revision-base.json` (written
by plan_mark.py)
and receives the intent log (`revise-intent.jsonl`). `RUNID` labels each task this script creates with
`craft/plan-run=<RUNID>`.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr
`plan_apply.py: reason-code: ...`) is a script that could not run or a failure after a write began; the message then
says how many writes had landed, and a re-run resumes.

    reshaped    a task was added or removed (a retitle is both) or a kept task's depends-on differs from the task's
                record: the tasks were written and the parent's
                `craft/plan-council-pending`
                mark is left, so the council runs next and its record step clears it. `parent: task/<name>`, one
                `write: <kind> | <record> | <detail>` line per write this run made. A task the revised plan no longer
                lists is dropped (`drop-child`: status `dropped` with the reason "removed at plan revision"), so
                neither the council nor the stop lists it again.
    unchanged   no task was added, removed or re-linked: the plan section was written (and any kept task whose
                delivers, test contract, files or resolves lines differ was rewritten, named in one
                `edited: <fields> | <title>` line each, `<fields>` listing which of delivers, test contract,
                files and resolves changed), the mark was cleared and no council runs. The same lines.
    stale       `changed: <what>` and a `remedy:`, nothing written: the parent's revision is neither the one
    plan_mark.py
                recorded nor one the intent log shows this run produced.
    refused     `reason-code:` and `remedy:`, nothing written: unsafe-plan-field, plan-not-readable, the shape check's
    own
                codes, revision-not-readable (and revision-keys, bad-type, bad-id from `check_file`), inputs-missing,
                inputs-mismatch, no-revision-base, no-plan, task-unreadable, bad-reply, narrowing-changed,
                out-of-scope-change, decision-ids-changed, question-changed, override-claim-mismatch,
                unclaimed-call-change, answer-claim-mismatch, critical-not-found, spec-change-not-parked,
                scope-claim-mismatch, covers-malformed, plan_write.py's narrowing codes (narrowing-not-on-coverage,
                narrowing-drops-everything), entry-not-folded-here, and the covers gate's code for a narrowing it
                refuses.

`revision.json` is `{answered: [Q<n>], overridden: [D<n>], criticals: [C<n>], spec_change: bool, given_back: [F<n>],
dropped: [AC<n>]}`, each list one id at
most once. It is the reviser's claim of what it did, and the script checks every part of it against the plan it
compares itself, never taking it as a record of anything:

    answered      exactly the ids of the `Q<n>:` lines of the reply.
    overridden    exactly the calls made alone (D<n>) whose text differs between the current and the revised plan, and
                  every id the `D<n>:` lines of the reply name.
    criticals     ids of Criticals the council review holds. The script reports them (`criticals:`) and writes no
                  disposition for them: only the operator's own reply settles a Critical.
    spec_change   true when the operator's words would change the spec; the revised plan must then hold a new parked
                  question that names `/lore:correct`. The spec is never written by this script.
    given_back    exactly the entries the revised plan's `give_backs` lists.
    dropped       exactly the criteria the revised narrowing drops that the current one does not.

The current plan is what the records hold (`read_current`): the `## Plan` section, the narrowing line and the child
tasks. The revised plan may change a goal, a design, the axioms, the unknowns, the reviewability line, the calls made
alone (their text only), the parked questions (new ones only) and the tasks. It may give back a follow-up entry still
folded into the parent (`give_backs` lists only the entries this revision gives back: one given back earlier is open
on the spec and no longer folded) and drop more criteria (its narrowing names every criterion dropped so far; the new
ones must be on the parent's coverage lines, at least one criterion must stay, and the reduced lists are certified with
covers_gate.py). Either one reshapes the plan, so the council reviews it again. It may not restore a dropped criterion
or reword the narrowing without dropping more (narrowing-changed), add prior art or change the design doc
(out-of-scope-change), add or remove a call (decision-ids-changed) or change or remove a parked question
(question-changed).

The writes, in this order, each skipped when it has already landed:

    create-child   one task per revised task the records lack, status `ready`, parent set, `--depends-on` its
                   dependencies' records, in an order that creates a task after what it depends on.
    update-child   one per task whose shape differs: its body and its depends-on edges. A task that did not change is
                   not written at all.
    drop-child     one per child task the revised plan no longer lists.
    parent-plan    the parent's `## Plan` section, written once against the revision just read: the revised plan's
                   lines (its `**Given back:**` block lists every entry given back so far, at the design or at a
                   revision), then the blocks the operator's calls live in. A narrowing rewrites the coverage lines and
                   the `**Narrowed:**` line, and a give-back takes its entry off the `**Folds:**` line; every other
                   line of the parent stays as it was.
    reopen-entry   one per give-back: the entry goes from `folded into` the parent back to `open` on the spec, with
                   its reason.
    clear-mark     (unchanged only, and only once the council has recorded a pass) the label
                   `craft/plan-council-pending` removed; a plan the council never reviewed keeps the mark.

The blocks. `**Answers:**` holds `- Q<n>. <the operator's words>` (plan_approve.read_answers reads it) and
`**Overrides:**` holds `- D<n>. <the operator's words>` (`read_overrides`), the words of the reply's `Q<n>:` and
`D<n>:` lines as the operator wrote them (surrounding white space trimmed, credential-like text redacted and control
characters escaped), taken from the stored reply and never from the reviser. `**Revisions:**` holds one line per
applied revision,
`- run <RUNID>: words <path in the run directory> (hash <hash>); <kind> ...`, linking the recorded words to the stored
file they came from.

Replay. The scope and claim checks compare the revised plan with the plan the records held before this revision, so
a re-run that finds this revision's `parent-plan` write logged or landed skips them (the records now hold the
revised plan) and goes on to settle the log. Before each write an `intent` line goes to the intent log and after it a
`done` line (the revision after). The route (reshaped or unchanged) is logged before the first write and a re-run
keeps it, so a re-run after a crash that left no task to write still sends a reshaped plan to the council. The list of
edited tasks is pinned before the first write too (the records hold the edits once written), so a re-run names the same
edited tasks. A re-run
accepts the parent revisions the log shows
this run produced and adopts the tasks already written, so a kill between writes resumes with no duplicate record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import events  # noqa: E402
import followup_gather as gather  # noqa: E402
import followup_dispose  # noqa: E402
import found_work  # noqa: E402
import markdown_section  # noqa: E402
import plan_approve  # noqa: E402
import plan_council  # noqa: E402
import plan_prepare  # noqa: E402
import plan_reply  # noqa: E402
import plan_shape  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, safe  # noqa: E402
import slice_create  # noqa: E402
from slice_create import IntentLog, Write  # noqa: E402

PROG = "plan_apply.py"
INTENT_FILE = "revise-intent.jsonl"
REVISION_FILE = "revision.json"
BASE_FILE = "revision-base.json"
INPUTS_FILE = "revision-inputs.json"
PENDING_LABEL = plan_prepare.PENDING_LABEL
KINDS = ("reply",)
FORMS = {"reply": plan_reply.FORM}
OVERRIDES_LABEL = "Overrides"
REVISIONS_LABEL = "Revisions"
MAX_WORDS_BYTES = 32 * 1024
SPEC_FIX = "/lore:correct"
REVISION_KEYS = ("answered", "overridden", "criticals", "spec_change", "given_back", "dropped")
_ID = {"answered": re.compile(r"Q[1-9][0-9]*"), "overridden": re.compile(r"D[1-9][0-9]*"),
       "criticals": re.compile(r"C[1-9][0-9]*"), "given_back": re.compile(r"F[1-9][0-9]*"),
       "dropped": re.compile(r"AC[1-9][0-9]*")}
_OVERRIDE_LINE = re.compile(r"^- (D[1-9][0-9]*)\. (.+)$")
_CHILD = re.compile(
    r"\*\*Delivers:\*\* (.*?)((?:\nResolves spec/[^#\s]+#F[1-9][0-9]*)*)\n\n\*\*Test contract:\*\*\n\n(.*)\n\n"
    r"\*\*Files:\*\* ([^\n]*)\n?", re.S)
_RESOLVES = re.compile(r"Resolves spec/[^#\s]+#(F[1-9][0-9]*)")
_REMEDIES = {
    "revision-not-readable": "the reviser's revision.json could not be read; revise again",
    "revision-keys": "revision.json must have exactly the keys answered, overridden, criticals, spec_change",
    "bad-type": "revision.json holds a value of the wrong type",
    "bad-id": "revision.json lists ids of the form Q<n>, D<n> and C<n>, each at most once",
    "no-revision-base": "the run holds no revision-base.json; reply to the stop again",
    "no-plan": "the parent holds no plan section; plan it first",
    "task-unreadable": "a child task's body is not in the form the plan wrote; correct it by hand, then revise again",
    "bad-reply": "reply in the form the stop shows",
    "narrowing-changed": "a revision may only drop more criteria: keep every criterion already dropped and the "
                         "narrowing as it is when nothing more is dropped",
    "out-of-scope-change": "a revision may not add prior art or change the design doc",
    "scope-claim-mismatch": "claim exactly the entries the revision gives back and the criteria it newly drops",
    "decision-ids-changed": "a revision may reword a call made alone but not add or remove one",
    "question-changed": "a revision may add a parked question but not change or remove one the plan holds",
    "override-claim-mismatch": (
        "name in `overridden` exactly the calls the revised plan changes, and every call you override"
    ),
    "unclaimed-call-change": "name in `overridden` every call the revised plan changes",
    "answer-claim-mismatch": "name in `answered` exactly the questions the operator's words answer",
    "critical-not-found": "name only Criticals the council review holds",
    "spec-change-not-parked": f"park a question that names {SPEC_FIX} instead of changing the spec",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


# --- the operator's words -------------------------------------------------------------------------------------


def parse_reply(text: str) -> plan_reply.Reply | None:
    """What the operator's reply says, or None when it has a problem plan_reply.parse reports or holds nothing a
    revision acts on (every line a Critical `accept` or `dispute`, which plan_dispose.py settles alone)."""
    reply = plan_reply.parse(text)
    return reply if not reply.problems and reply.asks_for_revision else None


# --- the current plan, read back from the records --------------------------------------------------------------


def read_overrides(body: str) -> dict[str, str]:
    """{D<n>: the operator's words} from the `**Overrides:**` block of the body's `## Plan` section."""
    return plan_write.block_entries(body, OVERRIDES_LABEL, _OVERRIDE_LINE)


def _plan_fields(section: str) -> dict:
    """goal, delta_design, reviewability, axioms and unknowns of the text of a `## Plan` section."""
    out: dict = {"goal": "", "delta_design": "", "reviewability": "", "axioms": [], "unknowns": []}
    keys = {"Goal": "goal", "Delta design": "delta_design", "Reviewability": "reviewability"}
    block = None
    for line in section.split("\n"):
        heading = plan_write._LABEL_LINE_RE.match(line)
        if heading:
            block = heading.group(1)
            if block in keys:
                out[keys[block]] = heading.group(2).strip()
        elif block == "Given Axioms (ground truth this plan rests on)" and line.startswith("- "):
            out["axioms"].append(line[2:])
        elif block == "Known Unknowns" and line.startswith("- [ ] "):
            out["unknowns"].append(line[len("- [ ] "):])
    return out


def _task_shape(task: dict) -> tuple:
    """A task as its record holds it: a change to any of these is an edited task, which the update-child write
    rewrites; whether the council reviews it is decided by added, removed and re-linked tasks (`_links`) alone."""
    return (task["title"], task["delivers"], task["test_contract"], tuple(task["files"]),
            tuple(sorted(task["depends_on"])), tuple(sorted(task["resolves"])))


_EDITED_FIELDS = (("delivers", "delivers"), ("test_contract", "test contract"), ("files", "files"),
                  ("resolves", "resolves"))


def _field_shape(task: dict, key: str):
    return tuple(sorted(task[key])) if key == "resolves" else task[key] if key != "files" else tuple(task[key])


def _edited_line(held: dict, form: dict) -> str:
    """`<fields> | <title>`: which of delivers, test contract, files and resolves differ (the title is the rest of the
    line after the first ` | `, so a title holding one stays whole)."""
    changed = [name for key, name in _EDITED_FIELDS if _field_shape(held, key) != _field_shape(form, key)]
    return f"{', '.join(changed)} | {form['title']}"


def _links(task: dict) -> tuple:
    """What the council's structure review turns on: which tasks a task depends on."""
    return tuple(sorted(task["depends_on"]))


def _record_form(task: dict) -> dict:
    """`task` (a plan.json task) as plan_write writes it into the task record and the body reads it back."""
    return {"title": task["title"], "delivers": plan_write._one(task["delivers"]),
            "test_contract": plan_write._contract_text(task["test_contract"]),
            "files": [
                f for f in plan_write.safe_keeping_paths(", ".join(task["files"]) or "none").split(", ") if f != "none"
            ],
            "depends_on": list(task["depends_on"]), "resolves": list(task["resolves"])}


def _child_task(name: str, record: plan_write.ParentRead, titles: dict[str, str]) -> dict:
    found = _CHILD.fullmatch(record.body)
    if found is None:
        raise Refusal(f"task/{name} is not in the form the plan wrote", "task-unreadable", 1)
    files = found.group(4).strip()
    return {"title": str(record.sidecar.get("title", name)), "delivers": found.group(1),
            "test_contract": found.group(3), "files": [] if files == "none" else files.split(", "),
            "depends_on": [titles[d] for d in record.sidecar.get("depends-on", []) if d in titles],
            "resolves": _RESOLVES.findall(found.group(2))}


class Current:
    """The plan the records hold.

    `plan` (plan.json's shape), `names` (task title -> record name), `read` (the parent).
    """

    def __init__(self, read: plan_write.ParentRead, plan: dict, names: dict[str, str], dropped: list[str]):
        self.read, self.plan, self.names, self.dropped = read, plan, names, dropped


def read_current(runner, parent: str) -> Current:
    name = parent.removeprefix("task/")
    read = plan_write._read_parent(runner, name)
    section = sp._section_text(read.body, plan_write.PLAN_HEADING)
    if not section:
        raise Refusal("the parent holds no plan section", "no-plan", 1)
    try:
        children = sorted(n for n, status in found_work._children_of(runner, read.vault, name) if status != "dropped")
    except found_work.Refusal as r:
        raise Refusal("the task list could not be read", r.reason_code, 2) from None
    records = {n: plan_write._read_in(runner, read.vault, n) for n in children}
    titles = {n: str(r.sidecar.get("title", n)) for n, r in records.items()}
    tasks = [_child_task(n, records[n], titles) for n in children]
    ordered = plan_write._order(tasks)
    decisions, questions = plan_write.read_plan_calls(read.body)
    fields = _plan_fields(section)
    design_doc, design_doc_repo = plan_write.read_doc_label(gather._labels(read.sidecar).get(plan_write.DESIGN_LABEL))
    plan = {**fields, "narrowing": sp._field(read.body, "Narrowed"), "tasks": ordered, "decisions": decisions,
            "questions": questions, "give_backs": [], "prior_art": [], "design_doc": design_doc,
            "design_doc_repo": design_doc_repo}
    return Current(read, plan, {title: n for n, title in titles.items()}, [])


# --- checking the revision against the plan ------------------------------------------------------------------


def _bad(code: str, what: str) -> Refusal:
    return Refusal(what, code, 1)


def _judge_revision(doc) -> None:
    if not isinstance(doc, dict):
        raise _Revision("revision-not-readable", "revision.json must hold one JSON object")
    if set(doc) != set(REVISION_KEYS):
        raise _Revision("revision-keys", f"revision.json must have exactly the keys {', '.join(REVISION_KEYS)}")
    if not isinstance(doc["spec_change"], bool):
        raise _Revision("bad-type", "spec_change must be true or false")
    for key, form in _ID.items():
        value = doc[key]
        if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
            raise _Revision("bad-type", f"{key} must be a list of ids")
        if not all(form.fullmatch(i) for i in value) or len(set(value)) != len(value):
            raise _Revision("bad-id", f"{key} must list ids of the form {form.pattern}, each at most once")


class _Revision(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


def _load_revision(path: Path) -> dict:
    try:
        raw = path.read_bytes()
        if len(raw) > plan_shape.MAX_PLAN_BYTES:
            raise ValueError
        return json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        raise _Revision("revision-not-readable", "revision.json is not readable JSON within the size cap") from None


def check_file(path: Path) -> tuple[str, str] | None:
    """None when the `revision.json` at `path` holds, or (reason-code, reason): the shape the step file's
    `file_checks` judges at the report."""
    try:
        _judge_revision(_load_revision(Path(path)))
    except _Revision as bad:
        return bad.code, str(bad)
    return None


def _rendered(plan: dict) -> tuple[list[dict], list[dict]]:
    """The calls and parked questions of `plan` as the records would hold them: a revised plan compared in the
    form the parent's plan section reads back in."""
    body = f"{plan_write.PLAN_HEADING}\n\n{plan_write._plan_content(plan)}\n"
    return plan_write.read_plan_calls(body)


def _coverage(body: str, label: str) -> list[str]:
    try:
        return plan_prepare._ids(body, label)
    except plan_prepare._Outcome:
        raise _bad("covers-malformed", f"the parent's **{label}:** line is not a list of ACn ids") from None


def _check_scope(cur: Current, plan: dict) -> tuple[list[str], plan_write.Narrowing | None]:
    """(the criteria the revised plan newly drops, the narrowing to write or None), after refusing a revision that
    adds prior art, changes the design doc, or restores, rewords or empties the narrowing. A revision may drop more
    criteria: its narrowing names every criterion dropped so far, and the new ones must be on the parent's coverage
    lines as the records hold them now."""
    if (plan["prior_art"] or plan["design_doc"] != cur.plan["design_doc"]
            or plan["design_doc_repo"] != cur.plan["design_doc_repo"]):
        raise _bad("out-of-scope-change", "the revised plan adds prior art or changes the design doc")
    now = cur.plan["narrowing"] or None
    wanted = plan_write._one(plan["narrowing"]) if plan["narrowing"] is not None else None
    if now == wanted:
        return [], None
    held = (plan_shape.parse_narrowing(now) or ([], ""))[0] if now else []
    parsed = plan_shape.parse_narrowing(wanted) if wanted is not None else None
    if parsed is None:
        raise _bad("narrowing-changed", "the revised plan restores the criteria the plan dropped")
    dropped, reason = parsed
    new = [c for c in dropped if c not in held]
    if not set(held) <= set(dropped) or not new:
        raise _bad("narrowing-changed", "the revised plan restores a dropped criterion or rewords the narrowing")
    body = cur.read.body
    step = plan_write._narrowing(f"dropped {', '.join(new)} — {reason}", _coverage(body, "Covers"),
                                 _coverage(body, "Partially covers"))
    return new, plan_write.Narrowing(dropped, step.reason, step.covers, step.partial)


def _check_scope_claim(revision: dict, plan: dict, dropped: list[str]) -> None:
    if (set(revision["given_back"]) != {b["entry"] for b in plan["give_backs"]}
            or set(revision["dropped"]) != set(dropped)):
        raise _bad("scope-claim-mismatch",
                   "the claim of entries given back or criteria dropped does not match the revised plan")


def _check_calls(cur: Current, decisions: list[dict], questions: list[dict]) -> set[str]:
    """The ids of the calls the revised plan changes, after refusing a plan that adds or removes a call or changes
    or removes a parked question."""
    held = {d["id"]: d for d in cur.plan["decisions"]}
    revised = {d["id"]: d for d in decisions}
    if set(held) != set(revised):
        raise _bad("decision-ids-changed", "the revised plan adds or removes a call made alone")
    by_id = {q["id"]: q for q in questions}
    if any(by_id.get(q["id"]) != q for q in cur.plan["questions"]):
        raise _bad("question-changed", "the revised plan changes or removes a parked question")
    return {i for i in held if held[i] != revised[i]}


def _check_claim(revision: dict, said: plan_reply.Reply, changed: set[str], cur: Current,
                 questions: list[dict]) -> None:
    overridden = set(revision["overridden"])
    if overridden - changed or set(said.overrides) - overridden:
        raise _bad("override-claim-mismatch", "the claim of overridden calls does not match the plan")
    if changed - overridden:
        raise _bad("unclaimed-call-change", "the revised plan changes a call the claim does not name")
    if set(revision["answered"]) != set(said.answers):
        raise _bad("answer-claim-mismatch", "the claim of answered questions does not match the operator's words")
    criticals = {c["id"] for c in plan_council.read_criticals(cur.read.body)}
    if not set(revision["criticals"]) <= criticals:
        raise _bad("critical-not-found", "the claim names a Critical the council review does not hold")
    if revision["spec_change"]:
        held = {q["id"] for q in cur.plan["questions"]}
        parked = [q for q in questions if q["id"] not in held
                  and SPEC_FIX in " ".join([q["question"], q["recommendation"], *(o["option"] for o in q["options"])])]
        if not parked:
            raise _bad("spec-change-not-parked", f"a spec change must be parked as a question that names {SPEC_FIX}")


# --- the parent body ---------------------------------------------------------------------------------------------


def _blocks(body: str, kind: str, said: plan_reply.Reply, revision: dict, ref: str, sha: str, run: str) -> str:
    answers = {**plan_approve.read_answers(body), **{i: safe(w) for i, w in said.answers.items()}}
    overrides = {**read_overrides(body), **{i: safe(w) for i, w in said.overrides.items()}}
    notes = [f"answered {', '.join(revision['answered'])}" if revision["answered"] else "",
             f"overridden {', '.join(revision['overridden'])}" if revision["overridden"] else "",
             f"claims to resolve {', '.join(revision['criticals'])}" if revision["criticals"] else ""]
    line = f"- run {run}: words {ref} (hash {sha}); {kind}" + "".join(f"; {n}" for n in notes if n)
    trail = [*(ln for ln in plan_write.block_lines(body, REVISIONS_LABEL) if ln != line), line]

    def ordered(found: dict[str, str]) -> list[str]:
        return [f"- {i}. {found[i]}" for i in sorted(found, key=lambda i: int(i[1:]))]

    parts = [(plan_approve.ANSWERS_LABEL, ordered(answers)), (OVERRIDES_LABEL, ordered(overrides)),
             (REVISIONS_LABEL, trail)]
    return "\n\n".join(f"**{label}:**\n" + "\n".join(lines) for label, lines in parts if lines)


def _replace_plan(body: str, content: str) -> str:
    lines, masked = markdown_section.split_body(body)
    try:
        located = markdown_section.section_range(lines, masked, plan_write.PLAN_HEADING, "duplicate-plan-heading")
    except Exception:
        located = None
    if located is None:
        raise Refusal("the parent's plan section could not be located", "no-plan", 1)
    start, end = located
    lines[start + 1:end] = ["", *content.split("\n"), ""]
    return "\n".join(lines).rstrip("\n") + "\n"


# --- the writes ------------------------------------------------------------------------------------------------


def _update_argv(ctx: plan_write.Ctx, name: str, revision: str, held: list[str], wanted: list[str]) -> list[str]:
    argv = sw.update_argv(f"task/{name}", ctx.vault, revision)
    for dep in wanted:
        if dep not in held:
            argv += ["--depends-on", dep]
    for dep in held:
        if dep not in wanted:
            argv += ["--unset-depends-on", dep]
    return argv


def _apply_update(ctx: plan_write.Ctx, cur: Current, task: dict) -> None:
    name = cur.names[task["title"]]
    read = plan_write._read_in(ctx.runner, ctx.vault, name)
    wanted = [ctx.children[t] for t in task["depends_on"]]
    argv = _update_argv(ctx, name, read.revision, list(read.sidecar.get("depends-on", [])), wanted)
    done = sw.write_record(ctx.runner, argv, plan_write._child_body(task, ctx.spec))
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        raise Refusal(f"lore could not update task/{name}", "child-write-failed", 2)


def _task_landed(ctx: plan_write.Ctx, task: dict) -> bool:
    name = ctx.children.get(task["title"])
    if name is None:
        return False
    try:
        record = plan_write._read_in(ctx.runner, ctx.vault, name)
        titles = {n: t for t, n in ctx.children.items()}
        return _task_shape(_child_task(name, record, titles)) == _task_shape(_record_form(task))
    except Refusal:
        return False


DROP_REASON = "removed at plan revision"


def _apply_drop(ctx: plan_write.Ctx, name: str) -> None:
    baseline = followup_dispose.baseline_of(ctx.runner, ctx.vault, name)
    if followup_dispose.drop_one(ctx.runner, ctx.vault, name, baseline,
                                 followup_dispose._dropped_note(DROP_REASON)) is not None:
        raise Refusal(f"lore could not drop task/{name}", "child-write-failed", 2)


def _dropped(ctx: plan_write.Ctx, name: str) -> bool:
    return followup_dispose._drop_landed(ctx.runner, ctx.vault, name, followup_dispose._dropped_note(DROP_REASON))


def build_writes(ctx: plan_write.Ctx, cur: Current, plan: dict, route: str) -> list[Write]:
    key, parent = ctx.digest, [ctx.parent_id]
    held = {t["title"]: t for t in cur.plan["tasks"]}
    writes: list[Write] = []
    for task in plan_write._order(plan["tasks"]):
        title, form = task["title"], _record_form(task)
        if title not in held:
            writes.append(Write(
                f"{key}:create-child:{title}", "create-child", "task/<new>",
                lambda task=task: f"{task['title']}; depends on {', '.join(task['depends_on']) or 'nothing'}",
                lambda: parent, lambda task=task: plan_write._apply_child(ctx, task),
                pending=lambda title=title: title not in ctx.children,
                landed=lambda title=title: title in ctx.children))
        elif _task_shape(held[title]) != _task_shape(form):
            writes.append(Write(
                f"{key}:update-child:{title}", "update-child", f"task/{cur.names[title]}",
                lambda task=task: f"{task['title']}", lambda: parent,
                lambda task=task: _apply_update(ctx, cur, task),
                pending=lambda task=task: not _task_landed(ctx, task),
                landed=lambda task=task: _task_landed(ctx, task)))
    wanted = {t["title"] for t in plan["tasks"]}
    for title, name in sorted(cur.names.items()):
        if title not in wanted:
            writes.append(Write(
                f"{key}:drop-child:{title}", "drop-child", f"task/{name}", lambda: DROP_REASON, lambda name=name: [
                    f"task/{name}"], lambda name=name: _apply_drop(ctx, name),
                pending=lambda name=name: not _dropped(ctx, name), landed=lambda name=name: _dropped(ctx, name)))
    writes.append(Write(
        f"{key}:parent-plan", "parent-plan", ctx.parent_id, lambda: "the plan sections", lambda: parent,
        lambda: plan_write.write_parent(ctx, lambda body: _replace_plan(
            plan_write.scope_lines(body, ctx.narrowing, ctx.given_back, ctx.spec), ctx.content)),
        pending=lambda: not plan_write._plan_landed(ctx), landed=lambda: plan_write._plan_landed(ctx)))
    writes += plan_write.reopen_writes(ctx)
    if route == "unchanged" and plan_council.read_passes(cur.read.body):
        marked = lambda: PENDING_LABEL in ctx.labels()  # noqa: E731
        writes.append(Write(
            f"{key}:clear-mark", "clear-mark", ctx.parent_id, lambda: f"{PENDING_LABEL} is cleared", lambda: parent,
            lambda: plan_write.write_label(ctx.runner, ctx.vault, ctx.parent_id, PENDING_LABEL, None), pending=marked,
            landed=lambda: not marked()))
    return writes


# --- running -------------------------------------------------------------------------------------------------------


def _refused(r: Refusal) -> plan_write.Outcome:
    return plan_write.Outcome(
        "refused",
        [
            f"reason-code: {r.reason_code}",
            "remedy: "
            + _REMEDIES.get(r.reason_code, plan_write._REMEDIES.get(r.reason_code, plan_write._DEFAULT_REMEDY)),
        ],
    )


def _read_words(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError
            raw = os.read(fd, MAX_WORDS_BYTES + 1)
        finally:
            os.close(fd)
        if len(raw) > MAX_WORDS_BYTES:
            raise ValueError
        return raw.decode("utf-8")
    except (OSError, ValueError):
        raise Refusal("the operator's words could not be read", "bad-reply", 1) from None


def _pinned(log: IntentLog, key: str, computed: str) -> str:
    """`computed`, pinned in the intent log under `key` by the first run: a re-run after the writes landed would
    compute something else from the records, so it reads the first run's value back instead."""
    for event in log.events:
        if event["key"] == key and event["event"] == "done":
            return event["write"]
    log.done(key, computed, {})
    return computed


def _run(args, runner, git) -> plan_write.Outcome:
    name, run_dir, repo, plan_path, plan, raw = plan_write.checked_args(args)
    try:
        revision = _load_revision(Path(args.revision))
        _judge_revision(revision)
    except _Revision as bad:
        raise Refusal(str(bad), bad.code, 1) from None
    words_path = Path(args.reply)
    text = _read_words(words_path)
    said = parse_reply(text)
    if said is None:
        raise Refusal("the operator's words are not a reply that asks for a revision", "bad-reply", 1)
    inputs = plan_write._inputs(run_dir, name)
    base = plan_write._read_run_file(run_dir, BASE_FILE, "no-revision-base")
    if base.get("parent") != name or not isinstance(base.get("revision"), str):
        raise Refusal("revision-base.json is not usable", "no-revision-base", 1)
    cur = read_current(runner, name)
    digest = hashlib.sha256(raw + text.encode("utf-8") + Path(args.revision).read_bytes()).hexdigest()[:12]
    ref, sha = _words_ref(words_path, run_dir), events.short_hash(text.encode("utf-8"))
    given_back = {b["entry"]: plan_write._clip_reason(b["reason"]) for b in plan["give_backs"]}
    listed = {b["entry"]: b["reason"] for b in plan_write.read_given_back(cur.read.body)}
    content = plan_write._plan_content({**plan, "give_backs": [
        {"entry": e, "reason": r} for e, r in {**listed, **given_back}.items()]})
    full = content + "\n\n" + _blocks(cur.read.body, args.kind, said, revision, ref, sha, args.run)
    ctx = plan_write.Ctx(runner, name, args.run, inputs["spec"], repo, cur.read.vault, plan, plan_path, digest, inputs,
                         base["revision"], given_back, None, full.strip("\n"), git, children=dict(
                             (t, n) for t, n in cur.names.items()))
    log = IntentLog(run_dir / INTENT_FILE)
    dropped: list[str] = []
    if not (plan_write._plan_landed(ctx) or any(e["key"] == f"{digest}:parent-plan" for e in log.events)):
        decisions, questions = _rendered(plan)
        dropped, ctx.narrowing = _check_scope(cur, plan)
        changed = _check_calls(cur, decisions, questions)
        _check_claim(revision, said, changed, cur, questions)
        _check_scope_claim(revision, plan, dropped)
        plan_write._check_entries(ctx)
        if ctx.narrowing is not None:
            slice_create._certify(sp.read_spec(runner, ctx.spec, ctx.vault).body, ctx.narrowing.covers,
                                  ctx.narrowing.partial, [])
    titles = {t["title"] for t in plan["tasks"]}
    removed = sorted(n for t, n in cur.names.items() if t not in titles)
    held = {t["title"]: t for t in cur.plan["tasks"]}
    reshaped = bool(removed) or bool(given_back) or bool(dropped) or any(
        t["title"] not in held or _links(held[t["title"]]) != _links(_record_form(t)) for t in plan["tasks"])
    edited = [_edited_line(held[t["title"]], _record_form(t)) for t in plan["tasks"]
              if t["title"] in held and _task_shape(held[t["title"]]) != _task_shape(_record_form(t))]
    route = _pinned(log, f"{digest}:route", "route:" + ("reshaped" if reshaped else "unchanged")).removeprefix("route:")
    # Not under the revision's digest prefix: council_inputs counts the `done` events under that prefix as writes.
    edited = json.loads(_pinned(log, f"edited:{digest}", "edited:" + json.dumps(edited)).removeprefix("edited:"))
    writes = build_writes(ctx, cur, plan, route)
    plan_write._settle(ctx, writes, log)
    stale = plan_write._stale(ctx, log)
    if stale:
        return plan_write.Outcome("stale", [f"changed: {c}" for c in stale] + ["remedy: reply to the stop again"])
    made = plan_write.apply_writes(ctx, writes, log)
    lines = [f"parent: {ctx.parent_id}", *(f"write: {w.line()}" for w in made)]
    for key, label in (("answered", "answered"), ("overridden", "overridden"), ("criticals", "criticals")):
        if revision[key]:
            lines.append(f"{label}: {', '.join(revision[key])}")
    if route == "unchanged":
        lines.extend(f"edited: {line}" for line in edited)
    return plan_write.Outcome(route, lines)


def _words_ref(path: Path, run_dir: Path) -> str:
    try:
        return path.resolve().relative_to(run_dir.resolve()).as_posix()
    except ValueError:
        return path.name


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=(__doc__ or "").splitlines()[0])
    for flag in ("--parent", "--plan", "--revision", "--reply", "--dir", "--run", "--repo"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--kind", required=True, choices=KINDS)
    return ap.parse_args(argv)


def main(argv: list[str], runner=None, git=None) -> int:
    return plan_write.run_main(
        PROG, lambda: _run(_parse(argv), runner or gather.lore_runner, git or plan_write._git), _refused)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
