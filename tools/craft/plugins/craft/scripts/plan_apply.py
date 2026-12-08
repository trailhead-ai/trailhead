#!/usr/bin/env python3
"""Plan apply: applies the revision a reviser worker wrote to the plan, and says whether the council must review it.

    plan_apply.py --parent P --plan FILE --revision FILE --reply FILE --kind K --dir DIR --run RUNID --repo R

`P` is the slice parent's task name, bare or `task/<name>`. `FILE` after `--plan` is the reviser's revised `plan.json`
(the shape plan_shape.py checks) and `FILE` after `--revision` its `revision.json`; the run's step adapter finds both
through the run's own log and never takes a path from a worker. `--reply` is the operator's stored words, which the
adapter checked against the hash the log recorded, and `K` is the answer kind they came with (`answer`, `override` or
`change`). `DIR` is the run directory: it holds `plan-inputs.json` and `revision-base.json` (written by plan_mark.py)
and receives the intent log (`revise-intent.jsonl`). `RUNID` labels each task this script creates with
`craft/plan-run=<RUNID>`.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr
`plan_apply.py: reason-code: ...`) is a script that could not run or a failure after a write began; the message then
says how many writes had landed, and a re-run resumes.

    reshaped    a task was added, removed or reshaped (its title, delivers, test contract, files, depends-on or resolves
                lines differ from the task's record): the tasks were written and the parent's `craft/plan-council-pending`
                mark is left, so the council runs next and its record step clears it. `parent: task/<name>`, one
                `write: <kind> | <record> | <detail>` line per write this run made. A task the revised plan no longer
                lists is dropped (`drop-child`: status `dropped` with the reason "removed at plan revision"), so
                neither the council nor the stop lists it again.
    unchanged   no task's existence or shape differs: the plan section was written, the mark was cleared and no council
                runs. The same lines.
    stale       `changed: <what>` and a `remedy:`, nothing written: the parent's revision is neither the one plan_mark.py
                recorded nor one the intent log shows this run produced.
    refused     `reason-code:` and `remedy:`, nothing written: unsafe-plan-field, plan-not-readable, the shape check's own
                codes, revision-not-readable (and revision-keys, bad-type, bad-id from `check_file`), inputs-missing,
                inputs-mismatch, no-revision-base, no-plan, task-unreadable, bad-reply, narrowing-changed,
                out-of-scope-change, decision-ids-changed, question-changed, override-claim-mismatch,
                unclaimed-call-change, answer-claim-mismatch, critical-not-found, spec-change-not-parked.

`revision.json` is `{answered: [Q<n>], overridden: [D<n>], criticals: [C<n>], spec_change: bool}`, each list one id at
most once. It is the reviser's claim of what it did, and the script checks every part of it against the plan it
compares itself, never taking it as a record of anything:

    answered      for an `answer` reply exactly the ids the operator's words answer, else empty.
    overridden    exactly the calls made alone (D<n>) whose text differs between the current and the revised plan, and
                  every id an `override` reply names.
    criticals     ids of Criticals the council review holds. The script reports them (`criticals:`) and writes no
                  disposition for them: only the operator's own reply settles a Critical.
    spec_change   true when the operator's words would change the spec; the revised plan must then hold a new parked
                  question that names `/lore:correct`. The spec is never written by this script.

The current plan is what the records hold (`read_current`): the `## Plan` section, the narrowing line and the child
tasks. The revised plan may change a goal, a design, the axioms, the unknowns, the reviewability line, the calls made
alone (their text only), the parked questions (new ones only) and the tasks. It may not change the narrowing, give
back an entry, add prior art or change the design doc (out-of-scope-change, narrowing-changed), add or remove a call
(decision-ids-changed) or change or remove a parked question (question-changed).

The writes, in this order, each skipped when it has already landed:

    create-child   one task per revised task the records lack, status `ready`, parent set, `--depends-on` its
                   dependencies' records, in an order that creates a task after what it depends on.
    update-child   one per task whose shape differs: its body and its depends-on edges. A task that did not change is
                   not written at all.
    drop-child     one per child task the revised plan no longer lists.
    parent-plan    the parent's `## Plan` section, written once against the revision just read: the revised plan's
                   lines, then the blocks the operator's calls live in. Every other line of the parent stays as it was.
    clear-mark     (unchanged only) the label `craft/plan-council-pending` removed.

The blocks. `**Answers:**` holds `- Q<n>. <the operator's words>` (plan_approve.read_answers reads it) and
`**Overrides:**` holds `- D<n>. <the operator's words>` (`read_overrides`), the words exactly as the operator wrote them
(surrounding white space trimmed), taken from the stored reply and never from the reviser. `**Revisions:**` holds one
line per applied revision, `- run <RUNID>: words <path in the run directory> (hash <hash>); <kind> ...`, linking the
recorded words to the stored file they came from.

Replay. Before each write an `intent` line goes to the intent log and after it a `done` line (the revision after). The
route (reshaped or unchanged) is logged before the first write and a re-run keeps it, so a re-run after a crash that
left no task to write still sends a reshaped plan to the council. A re-run accepts the parent revisions the log shows
this run produced and adopts the tasks already written, so a kill between writes resumes with no duplicate record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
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
import plan_shape  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402
from slice_create import IntentLog, Write  # noqa: E402

PROG = "plan_apply.py"
INTENT_FILE = "revise-intent.jsonl"
REVISION_FILE = "revision.json"
BASE_FILE = "revision-base.json"
INPUTS_FILE = "revision-inputs.json"
PENDING_LABEL = plan_prepare.PENDING_LABEL
KINDS = ("answer", "override", "change")
FORMS = {"answer": "Q<n>: <your words>", "override": "D<n>: <your words>", "change": "your change, in your own words"}
OVERRIDES_LABEL = "Overrides"
REVISIONS_LABEL = "Revisions"
MAX_WORDS_BYTES = 32 * 1024
SPEC_FIX = "/lore:correct"
REVISION_KEYS = ("answered", "overridden", "criticals", "spec_change")
_REPLY_LINE = {"answer": re.compile(r"(Q[1-9][0-9]*):[ \t]*(\S.*)"), "override": re.compile(r"(D[1-9][0-9]*):[ \t]*(\S.*)")}
_ID = {"answered": re.compile(r"Q[1-9][0-9]*"), "overridden": re.compile(r"D[1-9][0-9]*"),
       "criticals": re.compile(r"C[1-9][0-9]*")}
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
    "bad-reply": "reply in the form the stop shows for this kind of reply",
    "narrowing-changed": "a revision may not change the narrowing; revise again, leaving it as it is",
    "out-of-scope-change": "a revision may not give back an entry, add prior art or change the design doc",
    "decision-ids-changed": "a revision may reword a call made alone but not add or remove one",
    "question-changed": "a revision may add a parked question but not change or remove one the plan holds",
    "override-claim-mismatch": "name in `overridden` exactly the calls the revised plan changes, and every call you override",
    "unclaimed-call-change": "name in `overridden` every call the revised plan changes",
    "answer-claim-mismatch": "name in `answered` exactly the questions the operator's words answer",
    "critical-not-found": "name only Criticals the council review holds",
    "spec-change-not-parked": f"park a question that names {SPEC_FIX} instead of changing the spec",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


# --- the operator's words -------------------------------------------------------------------------------------


def parse_reply(kind: str, text: str) -> dict[str, str] | None:
    """What an operator's reply of `kind` says. `answer` and `override`: {id: words} from one `Q<n>: <words>` (or
    `D<n>: <words>`) line per entry, every non-blank line in that form, each id once, the words exactly as written
    with surrounding white space trimmed. `change`: {"change": the text, trimmed}. None when the reply is not in that
    form."""
    if kind == "change":
        return {"change": text.strip()} if text.strip() else None
    found: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _REPLY_LINE[kind].fullmatch(line.strip())
        if match is None or match.group(1) in found:
            return None
        found[match.group(1)] = match.group(2).strip()
    return found or None


# --- the current plan, read back from the records --------------------------------------------------------------


def read_overrides(body: str) -> dict[str, str]:
    """{D<n>: the operator's words} from the `**Overrides:**` block of the body's `## Plan` section."""
    return _block_entries(body, OVERRIDES_LABEL, _OVERRIDE_LINE)


def _block_lines(body: str, label: str) -> list[str]:
    lines, inside = [], False
    for line in sp._section_text(body, plan_write.PLAN_HEADING).split("\n"):
        heading = plan_write._LABEL_LINE_RE.match(line)
        if heading:
            inside = heading.group(1) == label
        elif inside and line.startswith("- "):
            lines.append(line)
    return lines


def _block_entries(body: str, label: str, form: re.Pattern) -> dict[str, str]:
    found = (form.match(line) for line in _block_lines(body, label))
    return {m.group(1): m.group(2).strip() for m in found if m}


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
    """A task as its record holds it: what a change to any of these means a reshaped task."""
    return (task["title"], task["delivers"], task["test_contract"], tuple(task["files"]),
            tuple(sorted(task["depends_on"])), tuple(sorted(task["resolves"])))


def _record_form(task: dict) -> dict:
    """`task` (a plan.json task) as plan_write writes it into the task record and the body reads it back."""
    return {"title": task["title"], "delivers": plan_write._one(task["delivers"]),
            "test_contract": plan_write._contract_text(task["test_contract"]),
            "files": [f for f in plan_write.safe_keeping_paths(", ".join(task["files"]) or "none").split(", ") if f != "none"],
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
    """The plan the records hold: `plan` (plan.json's shape), `names` (task title -> record name), `read` (the parent)."""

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
    doc = gather._labels(read.sidecar).get(plan_write.DESIGN_LABEL, "")
    plan = {**fields, "narrowing": sp._field(read.body, "Narrowed"), "tasks": ordered, "decisions": decisions,
            "questions": questions, "give_backs": [], "prior_art": [],
            "design_doc": doc.removeprefix(f"{plan_write.DESIGN_DIR}/") or None}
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


def _check_scope(cur: Current, plan: dict) -> None:
    now = cur.plan["narrowing"]
    wanted = plan_write._one(plan["narrowing"]) if plan["narrowing"] is not None else None
    if (now or None) != wanted:
        raise _bad("narrowing-changed", "the revised plan changes the narrowing")
    if plan["give_backs"] or plan["prior_art"] or plan["design_doc"] != cur.plan["design_doc"]:
        raise _bad("out-of-scope-change", "the revised plan gives back an entry, adds prior art or changes the design doc")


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


def _check_claim(revision: dict, kind: str, said: dict[str, str], changed: set[str], cur: Current,
                 questions: list[dict]) -> None:
    overridden = set(revision["overridden"])
    if overridden - changed or (kind == "override" and set(said) - overridden):
        raise _bad("override-claim-mismatch", "the claim of overridden calls does not match the plan")
    if changed - overridden:
        raise _bad("unclaimed-call-change", "the revised plan changes a call the claim does not name")
    if set(revision["answered"]) != (set(said) if kind == "answer" else set()):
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


def _blocks(body: str, kind: str, said: dict[str, str], revision: dict, ref: str, sha: str, run: str) -> str:
    answers = {**plan_approve.read_answers(body), **(said if kind == "answer" else {})}
    overrides = {**read_overrides(body), **(said if kind == "override" else {})}
    notes = [f"answered {', '.join(revision['answered'])}" if revision["answered"] else "",
             f"overridden {', '.join(revision['overridden'])}" if revision["overridden"] else "",
             f"claims to resolve {', '.join(revision['criticals'])}" if revision["criticals"] else ""]
    line = f"- run {run}: words {ref} (hash {sha}); {kind}" + "".join(f"; {n}" for n in notes if n)
    trail = [*(l for l in _block_lines(body, REVISIONS_LABEL) if l != line), line]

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


def _plan_landed(ctx: plan_write.Ctx) -> bool:
    return sp._section_text(ctx.parent().body, plan_write.PLAN_HEADING) == ctx.content


def _apply_plan(ctx: plan_write.Ctx) -> None:
    read = ctx.parent()
    argv = sw.update_argv(ctx.parent_id, ctx.vault, read.revision)
    done = sw.write_record(ctx.runner, argv, _replace_plan(read.body, ctx.content))
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        if _plan_landed(ctx):
            return
        if sw.revision_changed(ctx.runner, ctx.vault, ctx.parent_id, read.revision, "parent-not-found"):
            raise Refusal(f"{ctx.parent_id} changed after it was read", "stale-parent", 2)
        raise Refusal(f"lore could not write {ctx.parent_id}", "parent-write-failed", 2)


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


def _clear_mark(ctx: plan_write.Ctx) -> None:
    done = sw.write_record(ctx.runner, ["record", "update", ctx.parent_id, "--vault", ctx.vault, "--unset-label",
                                         PENDING_LABEL], None)
    if done is None or done.returncode != 0:
        raise Refusal(f"lore could not clear the {PENDING_LABEL} label of {ctx.parent_id}", "parent-write-failed", 2)


def _task_landed(ctx: plan_write.Ctx, cur: Current, task: dict) -> bool:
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
                pending=lambda task=task: not _task_landed(ctx, cur, task),
                landed=lambda task=task: _task_landed(ctx, cur, task)))
    wanted = {t["title"] for t in plan["tasks"]}
    for title, name in sorted(cur.names.items()):
        if title not in wanted:
            writes.append(Write(
                f"{key}:drop-child:{title}", "drop-child", f"task/{name}", lambda: DROP_REASON, lambda name=name: [
                    f"task/{name}"], lambda name=name: _apply_drop(ctx, name),
                pending=lambda name=name: not _dropped(ctx, name), landed=lambda name=name: _dropped(ctx, name)))
    writes.append(Write(
        f"{key}:parent-plan", "parent-plan", ctx.parent_id, lambda: "the plan sections", lambda: parent,
        lambda: _apply_plan(ctx), pending=lambda: not _plan_landed(ctx), landed=lambda: _plan_landed(ctx)))
    if route == "unchanged":
        marked = lambda: PENDING_LABEL in ctx.labels()  # noqa: E731
        writes.append(Write(
            f"{key}:clear-mark", "clear-mark", ctx.parent_id, lambda: f"{PENDING_LABEL} is cleared", lambda: parent,
            lambda: _clear_mark(ctx), pending=marked, landed=lambda: not marked()))
    return writes


# --- running -------------------------------------------------------------------------------------------------------


def _refused(r: Refusal) -> plan_write.Outcome:
    return plan_write.Outcome("refused", [f"reason-code: {r.reason_code}",
                                          f"remedy: {_REMEDIES.get(r.reason_code, plan_write._REMEDIES.get(r.reason_code, plan_write._DEFAULT_REMEDY))}"])


def _read_words(path: Path) -> str:
    try:
        raw = path.read_bytes()
        if len(raw) > MAX_WORDS_BYTES:
            raise ValueError
        return raw.decode("utf-8")
    except (OSError, ValueError):
        raise Refusal("the operator's words could not be read", "bad-reply", 1) from None


def _route(log: IntentLog, key: str, computed: str) -> str:
    for event in log.events:
        if event["key"] == key and event["event"] == "done":
            return event["write"].removeprefix("route:")
    log.done(key, f"route:{computed}", {})
    return computed


def _run(args, runner, git) -> plan_write.Outcome:
    name = args.parent.removeprefix("task/")
    sw.check_names(name)
    if not events.RUNID_RE.fullmatch(args.run):
        raise Refusal("--run must be a run id", "invalid-arguments", 2)
    run_dir, repo = Path(args.dir), Path(args.repo)
    if not run_dir.is_dir() or not repo.is_dir():
        raise Refusal("--dir and --repo must be existing directories", "invalid-arguments", 2)
    plan_path = Path(args.plan)
    plan, raw = plan_write._load_plan(plan_path)
    plan_write._check_fields(plan, repo)
    found = plan_shape.check_file(plan_path)
    if found is not None:
        raise Refusal(found[1], found[0], 1)
    try:
        revision = _load_revision(Path(args.revision))
        _judge_revision(revision)
    except _Revision as bad:
        raise Refusal(str(bad), bad.code, 1) from None
    words_path = Path(args.reply)
    text = _read_words(words_path)
    said = parse_reply(args.kind, text)
    if said is None:
        raise Refusal("the operator's words are not in the form of this kind of reply", "bad-reply", 1)
    inputs = plan_write._inputs(run_dir, name)
    base = plan_write._read_run_file(run_dir, BASE_FILE, "no-revision-base")
    if base.get("parent") != name or not isinstance(base.get("revision"), str):
        raise Refusal("revision-base.json is not usable", "no-revision-base", 1)
    cur = read_current(runner, name)
    decisions, questions = _rendered(plan)
    _check_scope(cur, plan)
    changed = _check_calls(cur, decisions, questions)
    _check_claim(revision, args.kind, said, changed, cur, questions)
    digest = hashlib.sha256(raw + text.encode("utf-8") + Path(args.revision).read_bytes()).hexdigest()[:12]
    ref, sha = _words_ref(words_path, run_dir), events.short_hash(text.encode("utf-8"))
    full = plan_write._plan_content(plan) + "\n\n" + _blocks(cur.read.body, args.kind, said, revision, ref, sha, args.run)
    ctx = plan_write.Ctx(runner, name, args.run, inputs["spec"], repo, cur.read.vault, plan, plan_path, digest, inputs,
                         base["revision"], {}, None, full.strip("\n"), git, children=dict(
                             (t, n) for t, n in cur.names.items()))
    log = IntentLog(run_dir / INTENT_FILE)
    titles = {t["title"] for t in plan["tasks"]}
    removed = sorted(n for t, n in cur.names.items() if t not in titles)
    held = {t["title"]: t for t in cur.plan["tasks"]}
    reshaped = bool(removed) or any(
        t["title"] not in held or _task_shape(held[t["title"]]) != _task_shape(_record_form(t)) for t in plan["tasks"])
    route = _route(log, f"{digest}:route", "reshaped" if reshaped else "unchanged")
    writes = build_writes(ctx, cur, plan, route)
    plan_write._settle(ctx, writes, log)
    stale = plan_write._stale(ctx, log)
    if stale:
        return plan_write.Outcome("stale", [f"changed: {c}" for c in stale] + ["remedy: reply to the stop again"])
    made: list[Write] = []
    try:
        for w in writes:
            if w.pending is not None and not w.pending():
                continue
            log.intent(w.key, w.kind, plan_write._revisions(ctx, w.records()))
            w.apply()
            made.append(w)
            log.done(w.key, w.kind, plan_write._revisions(ctx, w.records()))
    except Refusal as r:
        raise plan_write._Wrote(r, len(made))
    lines = [f"parent: {ctx.parent_id}", *(f"write: {w.line()}" for w in made)]
    for key, label in (("answered", "answered"), ("overridden", "overridden"), ("criticals", "criticals")):
        if revision[key]:
            lines.append(f"{label}: {', '.join(revision[key])}")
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
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        try:
            outcome = _run(args, runner, git or plan_write._git)
        except Refusal as r:
            if r.reason_code in ("invalid-arguments", "invalid-name", "intent-log-unreadable", "unsafe-output"):
                raise
            outcome = _refused(r)
    except plan_write._Wrote as wrote:
        print(f"{PROG}: written: {wrote.landed} write(s) landed before this refusal; a re-run resumes", file=sys.stderr)
        emit_refusal(PROG, wrote.refusal)
        return 2
    except Refusal as r:
        emit_refusal(PROG, r)
        return 2
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome.name}")
    for line in outcome.lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
