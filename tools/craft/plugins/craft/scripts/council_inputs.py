#!/usr/bin/env python3
"""Council inputs: the plan step file's `council` script step. It gathers what the four reviewers read into one
file, so a reviewer is handed that file's path and nothing else.

    council_inputs.py --parent P --dir DIR [--repo R] [--scope full|revision --apply-result FILE]

`P` is the slice parent's task name, bare or `task/<name>`. `DIR` is the run directory the file lands in. `R` is the
repository the plan builds in: its `CLAUDE.md`, when it has one, is the agent-instruction file the maturity
resolution falls back on. The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every
outcome. Exit 2 (stderr `council_inputs.py: reason-code: ...`) is a script that could not run.

`--scope` is `full` (the default: the council reviews the whole plan) or `revision` (the council reviews only what
the revision just applied changed). The plan step adapter decides it from the step that routed into the council step
and never from a worker; `--apply-result` is then the apply step's stored result (`apply-result.json`), whose
`write:` lines name the child tasks the revision created, updated or dropped. When a line names a task that is not
one of the parent's children, or a created task whose title matches no child or two, the pass is written as `scope:
full` with no `changed`, `dropped` or `prior`: the council reviews the whole plan rather than skip what it cannot place.
The same holds when the apply invocation resumed: its `write:` lines list only the writes it made, so the pass is
`full` unless the intent log (`revise-intent.jsonl` in `DIR`) holds exactly one `done` write per line.

    inputs    `inputs: <path>`: `council-inputs.json` was written.
    refused   `reason-code: <code>` and `remedy: <words>`, nothing written. Codes: no-plan (the parent holds no
              `## Plan` section), not-a-slice-parent, parent-not-found, parent-ambiguous, invalid-name,
              spec-link-missing, spec-link-ambiguous, spec-not-found, covers-malformed, criterion-not-found, and the
              maturity renderer's own reason-code when it refuses the spec's stamp or the agent-instruction file
              (a council is never run at an uncalibrated severity).

`council-inputs.json` is written atomically with mode 0600 and holds exactly these keys (INPUT_KEYS), each text
neutralized and credential-scrubbed, and in revision scope also REVISION_KEYS:

    parent          the bare parent task name
    title           the parent's title
    spec            the bare name of the linked spec
    value_claim     the parent's `**Value claim:**` text ("" when it has none)
    narrowed        the parent's `**Narrowed:**` line ("" when the slice was not narrowed)
    plan            the parent's `## Plan` section text; never an earlier council pass
    scope           `full` or `revision`
    children        [{name, title, body}] one per child task of the parent that is not dropped, in name order
    criteria        {ACn: the criterion's own words} for the ids on the parent's `**Covers:**` line
    maturity        {level, basis, block}: maturity_bars.py's calibration block for the spec
    cross_cutting   CROSS_CUTTING: the extra Critical bars a reviewer of any lens may raise

    changed         revision scope only: the names of the child tasks the revision created or updated, read from
                    the apply step's own `write:` lines
    dropped         revision scope only: [{name, title}] the child tasks the revision dropped, read from the apply
                    step's `drop-child` lines
    dependents      revision scope only: [{name, title}] the child tasks that are not themselves in `changed` and
                    depend directly on a task in `changed`, whose review the revision of that task may have broken
    prior           revision scope only, the one place the inputs carry an earlier council pass: {critical: [{id,
                    title, disposition}] (each earlier Critical at its latest line, disposition null while it has
                    none), important: [title], minor: [title]}; important and minor hold at most MAX_PRIOR_TITLES
                    entries each, oldest pass first, and keep the newest entries; critical is never cut

Nothing is written to a record.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import plan_apply  # noqa: E402
import plan_council  # noqa: E402
import plan_prepare  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe  # noqa: E402

PROG = "council_inputs.py"
INPUTS_FILE = "council-inputs.json"
INPUT_KEYS = ("parent", "title", "spec", "value_claim", "narrowed", "plan", "scope", "children", "criteria",
              "maturity", "cross_cutting")
MAX_PRIOR_TITLES = 50
REVISION_KEYS = ("changed", "dropped", "dependents", "prior")
SCOPES = ("full", "revision")
PLAN_HEADING = "## Plan"
CROSS_CUTTING = (
    "Cross-cutting Critical you may also raise (any lens):\n"
    "- Spec drift: the plan's tasks, summed, do not satisfy the spec's acceptance criteria\n"
    "- Hidden scope expansion: the plan touches a subsystem the spec did not claim\n"
    "- Reversibility unnamed: the plan deploys something hard to roll back without naming a rollback path"
)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def _all_writes_made(run_dir: Path, lines: list[str]) -> bool:
    """True when the apply invocation made every write of its revision: the intent log holds one `done` per `write:`
    line for the revision of its latest route entry, and no more. A resumed apply skips the writes that already
    landed and lists only the rest, so its lines are a part of what the revision changed."""
    try:
        events = plan_apply.IntentLog(run_dir / plan_apply.INTENT_FILE).events
    except Refusal:
        return False
    digests = [e["key"].rpartition(":route")[0] for e in events if e["event"] == "done" and e["key"].endswith(":route")]
    if not digests:
        return False
    prefix = digests[-1] + ":"
    done = {e["key"] for e in events if e["event"] == "done" and e["key"].startswith(prefix)
            and e["key"] != prefix + "route"}
    return len(done) == len(lines)


def _well_formed(writes) -> bool:
    return isinstance(writes, list) and bool(writes) and all(
        isinstance(line, str) and line.count(" | ") >= 2 for line in writes)


def _revision(result: str, held: list[tuple[str, str]], children: list[dict], titles_of,
              run_dir: Path) -> tuple[list[str], list[dict]] | None:
    """What the apply step's `write:` lines say the revision created, updated and dropped: the names of the changed
    child tasks and the {name, title} of the dropped ones. None when a line names a task that is not one of the
    parent's children (a drop-child line: not one of its dropped children), or a created task whose title matches no
    child or matches two, or when `write:` is not a non-empty list of `kind | record | detail` lines, or when the
    apply invocation did not make every write of the revision (it resumed): the council then reviews the whole plan,
    so nothing the revision did goes unreviewed."""
    try:
        writes = json.loads(Path(result).read_text(encoding="utf-8"))["fields"]["write"]
    except (OSError, ValueError, KeyError, TypeError):
        raise plan_prepare._refused("apply-result-missing", "run the revision's apply step before the council")
    if not _well_formed(writes) or not _all_writes_made(run_dir, writes):
        return None
    live = {c["name"] for c in children}
    gone = {name for name, status in held if status == "dropped"}
    by_title: dict[str, list[str]] = {}
    for c in children:
        by_title.setdefault(c["title"], []).append(c["name"])
    changed: set[str] = set()
    dropped: list[dict] = []
    for line in writes:
        kind, _, rest = line.partition(" | ")
        target, _, detail = rest.partition(" | ")
        name = target.removeprefix("task/")
        if kind == "update-child":
            if name not in live:
                return None
            changed.add(name)
        elif kind == "create-child":
            made = by_title.get(gather.sanitize_title(detail.rpartition("; depends on ")[0]), [])
            if len(made) != 1:
                return None
            changed.add(made[0])
        elif kind == "drop-child":
            if name not in gone:
                return None
            dropped.append({"name": name, "title": titles_of(name)})
    return sorted(changed), sorted(dropped, key=lambda d: d["name"])


def _prior(body: str) -> dict:
    passes = plan_council.read_passes(body)
    return {
        "critical": [{"id": c["id"], "title": gather.sanitize_title(c["title"]), "disposition":
                      gather.sanitize_title(c["disposition"]) if c["disposition"] else None}
                     for c in plan_council.read_criticals(body)],
        "important": [gather.sanitize_title(t["title"])
                      for one in passes for t in one["important"]][-MAX_PRIOR_TITLES:],
        "minor": [gather.sanitize_title(t["title"]) for one in passes for t in one["minor"]][-MAX_PRIOR_TITLES:],
    }


def _decide(runner, args, out_dir: Path) -> plan_prepare._Outcome:
    name = args.parent.removeprefix("task/")
    if not gather._shape_ok(name):
        raise plan_prepare._refused("invalid-name", "pass a parent name made of letters, digits, '.', '_', '-' and '/'")
    vault, sidecar, body = plan_prepare._find_parent(runner, name)
    if plan_prepare.PARENT_LABEL not in gather._labels(sidecar):
        raise plan_prepare._refused("not-a-slice-parent", "review a task that carries the craft/slice-parent label")
    plan = sp._section_text(body, PLAN_HEADING)
    if not plan.strip():
        raise plan_prepare._refused("no-plan", "the parent holds no plan section to review")
    spec = plan_prepare._spec_name(sidecar)
    try:
        read = sp.read_spec(runner, spec, vault)
    except Refusal as r:
        raise plan_prepare._refused(r.reason_code, "name a spec record that exists in exactly one vault")
    criteria = plan_prepare._criteria(read.body, plan_prepare._ids(body, "Covers"))
    agent_file, _ = plan_prepare._repo_files(args.repo, read.body)
    maturity = plan_prepare._maturity(read.body, agent_file)
    held = sorted(found_work._children_of(runner, vault, name))
    children = []
    depends_on: dict[str, set[str]] = {}
    for child, status in held:
        if status == "dropped":
            continue
        record = plan_write._read_in(runner, vault, child)
        children.append({"name": child, "title": gather.sanitize_title(str(record.sidecar.get("title", child))),
                         "body": plan_prepare._lines(record.body)})
        depends_on[child] = set(record.sidecar.get("depends-on", []))
    revised = None
    if args.scope == "revision":
        revised = _revision(args.apply_result, held, children, lambda child: gather.sanitize_title(
            str(plan_write._read_in(runner, vault, child).sidecar.get("title", child))), out_dir)
    doc = {
        "parent": name, "title": gather.sanitize_title(str(sidecar.get("title", name))), "spec": spec,
        "value_claim": safe(sp._field(body, "Value claim") or ""),
        "narrowed": safe(sp._field(body, "Narrowed") or ""),
        "plan": plan_prepare._lines(plan), "scope": "revision" if revised else "full",
        "children": children, "criteria": criteria, "maturity": maturity,
        "cross_cutting": CROSS_CUTTING,
    }
    if revised:
        changed = set(revised[0])
        doc["changed"], doc["dropped"], doc["prior"] = revised[0], revised[1], _prior(body)
        doc["dependents"] = [{"name": c["name"], "title": c["title"]} for c in children
                             if c["name"] not in changed and depends_on[c["name"]] & changed]
    path = out_dir / INPUTS_FILE
    sp.write_json_atomically(str(path), doc)
    return plan_prepare._Outcome("inputs", f"inputs: {path}")


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
        ap.add_argument("--parent", required=True)
        ap.add_argument("--dir", required=True)
        ap.add_argument("--repo")
        ap.add_argument("--scope", choices=SCOPES, default="full")
        ap.add_argument("--apply-result")
        args = ap.parse_args(argv)
        if args.scope == "revision" and not args.apply_result:
            raise Refusal("--scope revision needs --apply-result", "invalid-arguments", 2)
        out_dir = Path(args.dir)
        if not out_dir.is_dir():
            raise Refusal("--dir must be an existing directory", "invalid-arguments", 2)
        try:
            outcome = _decide(runner, args, out_dir)
        except Refusal as r:
            if r.exit_code == 2:
                raise
            outcome = plan_prepare._refused(r.reason_code, "correct the record the code names and run this step again")
        except plan_prepare._Outcome as done:
            outcome = done
    except Refusal as r:
        return emit_refusal(PROG, r)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome.name}")
    for line in outcome.lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
