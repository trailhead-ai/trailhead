#!/usr/bin/env python3
"""Plan prepare: the plan step file's `prepare` script step. It validates the slice parent a plan is made for,
brings in the follow-up entries the parent folds, gathers what a plan is designed from into one file, and reports
which way the step goes.

    plan_prepare.py --parent P --dir DIR [--repo R] [--vault V] [--gather]

`P` is the slice parent's task name, bare or `task/<name>`; it must match the safe-name shape with no `..` segment
and no leading `-` (give such a value as `--parent=<value>`). `DIR` is the run directory the inputs file lands in.
`R` is where the run started: a repository the plan builds in, or a camp workspace root (a directory whose
`manifest.json` lists a member checkout directly inside it, run_dir.workspace_root), which is not itself a repository.
In a repository, its `CLAUDE.md`, when it has one, is the agent-instruction file the maturity resolution falls back
on, and its directory name is the migration bar's target repository when the spec's stamp names several. At a
workspace root the workspace's own `CLAUDE.md` is never read: the target is the one workspace member the spec's
`## Maturity` stamp names, and that member's `CLAUDE.md` is the agent-instruction file; when the stamp names no
member, or more than one, there is no target and no agent-instruction file.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome, a refusal
included, so the engine branches on the line alone. Exit 2 (stderr `plan_prepare.py: reason-code: ...`) is a
script that could not run: bad usage or an unexpected failure. Checks run in this order and the first to fire
decides:

    refused   `reason-code: <code>` and `remedy: <words>`, nothing written. Codes: invalid-name (the parent
              argument or the spec its link names), parent-not-found, parent-ambiguous, not-a-slice-parent (no
              `craft/slice-parent` label), status-not-open, spec-link-missing, spec-link-ambiguous,
              spec-not-found, spec-not-ready (the linked spec is not `ready`), already-planned (the parent holds a
              `## Plan` or `## Council Review` section, or has child tasks, and carries neither mark below: the
              remedy names `/craft:execute task/<parent>`), write-interrupted (the parent carries
              `craft/plan-write-run`: an earlier run began writing the plan and did not finish, and the remedy names
              that run so it is resumed and the plan is never routed to execute), covers-malformed,
              criterion-not-found, a stamp or agent-instruction-file refusal from the maturity and migration
              renderers, and search-failed.
    pending   the parent carries `craft/plan-council-pending` (this decides before the approval mark).
    stop      the parent carries `craft/plan-awaiting-approval`.
    design    neither mark, and nothing planned yet.
    gathered  `--gather` only: the checks above passed and the inputs file was written (see below).

The outcomes pending and stop write the inputs file, so a run resumed in a new run directory has it. The outcome
design writes only `prior-art-inputs.json` (PRIOR_ART_KEYS: `title` and `value_claim`, atomically, mode 0600) and no
`plan-inputs.json`: a worker may read any file in its run directory, so the prior-art scout, which holds a web tool,
must find no vault text there. The run's `gather` step runs this script again with `--gather`, after the scout, and
that run writes `plan-inputs.json` (and prints `outcome: gathered`); every check above still applies to it.
Before it is written, each open entry the parent's `**Folds:**` line names (`spec/<spec>#F<n>`; an id of another
spec or one that is not `F<n>` is skipped) is folded into the parent through found_work.py `entry`. A fold that
fails never changes the outcome: stdout then carries `fold-failed: <reason-code>` and `fold-entries: F1, ...`, and
the entries stay open. Entries folded by this pass print as `folded: F1, ...`. An entry already folded is left
alone and nothing is written for it. These are the only record writes this script makes.

Every outcome that does not refuse also reads, through spec_adapt.py's read-only listing, the numbers of the spec's
change-history entries the parent has not adapted to, and prints them as `unadapted: 4, 6` (numbers only, no
criterion text; no line when there are none). The plan stop shows them beside `/craft:adapt`. A listing that
cannot be read prints `unadapted-check-failed: <reason-code>` and the outcome is the one it would have been; the
listing writes nothing.

`plan-inputs.json` is written atomically with mode 0600 and holds exactly these keys (INPUT_KEYS):

    parent             the bare parent task name
    title              the parent's title
    spec               the bare name of the linked spec
    value_claim        the parent's `**Value claim:**` text ("" when it has none)
    covers             the ids on the parent's `**Covers:**` line, in order
    partial_covers     the ids on its `**Partially covers:**` line
    enumerated_states  the parent's `## Enumerated states` section text ("" when it has none)
    criteria           {ACn: the criterion's own words} for exactly the `covers` ids (spec_parts.py reading)
    open_questions     the spec's `## Open Questions` text ("" when absent)
    folded_entries     the entries folded into the parent, as found_work.py `entries --folded-into` prints them
                       ("" when none)
    migration_bar      {level, basis, target_repo, suppressed, block}: migration_bar.py's resolution; `suppressed`
                       is true only when the block's whole token is `suppressed:`, never `not-suppressed:`
    maturity           {level, basis, block}: maturity_bars.py's calibration block for the spec
    hits               {lessons, decisions, dropped_tasks}: each a list of {id, title} from `lore search` on the
                       title's terms, at most HIT_LIMIT per list
    members            the directory names of the workspace members, in manifest order, when `R` is a camp
                       workspace root; empty otherwise. A plan's design doc is committed in one of them
                       (plan_shape.py's `design_doc_repo`)

No other part of the spec body is copied into the file. Everything read from the vault is neutralized and
credential-scrubbed before it is written.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_gather  # noqa: E402
import covers_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import maturity_bars  # noqa: E402
import markdown_section  # noqa: E402
import maturity_stamp  # noqa: E402
import migration_bar  # noqa: E402
import run_dir  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe  # noqa: E402

PROG = "plan_prepare.py"
INPUTS_FILE = "plan-inputs.json"
PRIOR_ART_FILE = "prior-art-inputs.json"
PRIOR_ART_KEYS = ("title", "value_claim")
INPUT_KEYS = (
    "parent", "title", "spec", "value_claim", "covers", "partial_covers", "enumerated_states", "criteria",
    "open_questions", "folded_entries", "migration_bar", "maturity", "hits", "members",
)
PARENT_LABEL = "craft/slice-parent"
AWAITING_LABEL = "craft/plan-awaiting-approval"
PENDING_LABEL = "craft/plan-council-pending"
WRITING_LABEL = "craft/plan-write-run"
PLAN_HEADINGS = (("## Plan", "duplicate-plan-heading"), ("## Council Review", "duplicate-council-review-heading"))
STATES_HEADING = "## Enumerated states"
HIT_LIMIT = 10
TERM_LIMIT = 5
_TERM_RE = re.compile(r"[A-Za-z0-9]{4,}")
_FOLD_REF_RE = re.compile(r"^spec/([^#\s]+)#(F[1-9][0-9]*)$")
_BAR_TOKEN_RE = re.compile(r"— (not-suppressed|suppressed): ")
_REASON_RE = re.compile(r"reason-code: ([a-z0-9-]+)")
_HIT_QUERIES = (
    ("lessons", "lesson", "kind:lesson"),
    ("decisions", "decision", "kind:decision"),
    ("dropped_tasks", "task", "kind:task status:dropped"),
)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


class _Outcome(Exception):
    def __init__(self, name: str, *lines: str):
        self.name = name
        self.lines = lines


def _refused(code: str, remedy: str) -> _Outcome:
    return _Outcome("refused", f"reason-code: {code}", f"remedy: {remedy}")


def _find_parent(runner, name: str) -> tuple[str, dict, str]:
    found = []
    try:
        for vault in gather.list_vaults(runner):
            sidecar = gather._show(runner, vault, f"task/{name}")
            if sidecar is not None and sidecar.get("kind") == "task":
                found.append((vault, sidecar))
    except gather.GatherError as err:
        raise _refused(err.reason, "lore could not be read; run this step again")
    if not found:
        raise _refused("parent-not-found", "name a slice parent task that exists in a vault")
    if len(found) > 1:
        raise _refused("parent-ambiguous", "the parent name is held by more than one vault")
    vault, sidecar = found[0]
    _, body, _, layer = sw.read_record(runner, vault, f"task/{name}", "parent-not-found", personal_only=False)
    return vault, sidecar, checklist_gather._unescape(body) if layer == "shared" else body


def _spec_name(sidecar: dict) -> str:
    specs = sorted(gather._related(sidecar, "spec"))
    if not specs:
        raise _refused("spec-link-missing", "link the parent to its ready spec with --related spec=<name>")
    if len(specs) > 1:
        raise _refused("spec-link-ambiguous", "the parent must link exactly one spec")
    if not gather._shape_ok(specs[0]):
        raise _refused("invalid-name", "the parent's spec link is not a usable record name")
    return specs[0]


def _has_children(runner, vault: str, parent: str) -> bool:
    try:
        return bool(found_work._children_of(runner, vault, parent))
    except found_work.Refusal as r:
        raise _refused(r.reason_code, "the task list could not be read; run this step again")


def _has_plan_sections(body: str) -> bool:
    lines, masked = markdown_section.split_body(body)
    for heading, code in PLAN_HEADINGS:
        try:
            if markdown_section.section_range(lines, masked, heading, code) is not None:
                return True
        except covers_gate.DuplicateHeadingError:
            return True
    return False


def _ids(body: str, label: str) -> list[str]:
    text = sp._field(body, label)
    if text is None:
        return []
    try:
        return covers_gate.parse_covers(text, f"**{label}:**")
    except ValueError:
        raise _refused("covers-malformed", f"fix the parent's **{label}:** line to ACn ids separated by commas")


def _lines(text: str) -> str:
    return "\n".join(safe(line) for line in text.split("\n"))


def _criteria(spec_body: str, ids: list[str]) -> dict[str, str]:
    try:
        words = checklist_gather._criteria(spec_body)
    except covers_gate.DuplicateHeadingError as err:
        raise _refused(err.reason_code, "the spec's criteria heading appears twice; repair the spec")
    missing = [c for c in ids if words.get(c) is None]
    if missing:
        raise _refused("criterion-not-found", f"the spec holds no criterion {', '.join(missing)}")
    return {c: checklist_gather._clean(words[c]) for c in ids}


def workspace_members(repo: str | None) -> list[str]:
    """The names of the member checkouts directly inside `repo` when it is a camp workspace root, else empty."""
    found = run_dir.workspace_root(repo) if repo else None
    listed = run_dir._member_paths(found[0]) if found is not None else None
    if found is None or listed is None:
        return []
    return list(dict.fromkeys(Path(p).name for p in listed[1] if Path(p).parent == found[0]))


def _stamped(spec_body: str) -> list[str]:
    try:
        return list(maturity_stamp.parse_entries(spec_body))
    except maturity_stamp.StampError:
        return []


def _repo_files(repo: str | None, spec_body: str) -> tuple[str | None, str | None]:
    """(agent-instruction file, target repository name) for the run started at `repo` (see the module docstring)."""
    if not repo:
        return None, None
    members = workspace_members(repo)
    if members:
        targets = [m for m in _stamped(spec_body) if m in members]
        if len(targets) != 1:
            return None, None
        repo = str(Path(repo) / targets[0])
    path = Path(repo) / "CLAUDE.md"
    return (str(path) if path.is_file() else None), Path(repo).resolve().name


def _migration_bar(spec_body: str, agent_file: str | None, repo_name: str | None) -> dict:
    try:
        try:
            level, basis, target = migration_bar.resolve_target_level(spec_body, None, agent_file)
        except migration_bar.RenderError as err:
            if err.reason_code != "target-repo-required" or repo_name is None:
                raise
            level, basis, target = migration_bar.resolve_target_level(spec_body, repo_name, agent_file)
    except (migration_bar.RenderError, maturity_bars.RenderError) as err:
        raise _refused(err.reason_code, "repair the spec's Maturity section or the repository's CLAUDE.md")
    block = migration_bar.render(level, basis, target)
    token = _BAR_TOKEN_RE.search(block)
    return {
        "level": level,
        "basis": basis,
        "target_repo": target,
        "suppressed": bool(token) and token.group(1) == "suppressed",
        "block": block,
    }


def _maturity(spec_body: str, agent_file: str | None) -> dict:
    try:
        level, basis, entries = maturity_bars.resolve_level(spec_body, agent_file)
    except maturity_bars.RenderError as err:
        raise _refused(err.reason_code, "repair the spec's Maturity section or the repository's CLAUDE.md")
    waived, notices = maturity_bars.find_waivers(spec_body)
    return {"level": level, "basis": basis, "block": maturity_bars.render(level, basis, entries, waived, notices)}


def _terms(title: str) -> list[str]:
    seen: list[str] = []
    for word in _TERM_RE.findall(title.lower()):
        if word not in seen:
            seen.append(word)
    return seen[:TERM_LIMIT]


def _hits(runner, title: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {key: [] for key, _, _ in _HIT_QUERIES}
    for key, kind, query in _HIT_QUERIES:
        for term in _terms(title):
            try:
                doc = gather._call_json(runner, ["search", f"{query} {term}", "--json", "--limit", str(HIT_LIMIT)])
            except gather.GatherError:
                raise _refused("search-failed", "lore search failed; run this step again")
            hits = doc.get("hits") if isinstance(doc, dict) else None
            if not isinstance(hits, list):
                raise _refused("search-failed", "lore's search reply was not readable; run this step again")
            for hit in hits:
                hit_id = hit.get("id") if isinstance(hit, dict) else None
                name = hit_id.rsplit("/", 1)[-1] if isinstance(hit_id, str) else ""
                row = {"id": f"{kind}/{name}", "title": gather.sanitize_title(str(hit.get("title", "")))}
                if (
                    hit.get("kind") == kind
                    and gather._shape_ok(name)
                    and row not in out[key]
                    and len(out[key]) < HIT_LIMIT
                ):
                    out[key].append(row)
    return out


def _named(body: str, spec: str) -> list[str]:
    text = sp._field(body, "Folds") or ""
    refs = [m for ref in text.split(",") if (m := _FOLD_REF_RE.match(ref.strip()))]
    return list(dict.fromkeys(m.group(2) for m in refs if m.group(1) == spec))


def _fold(runner, env, spec: str, parent: str, vault: str, body: str) -> tuple[list[str], str | None]:
    """(entries folded by this pass, the reason-code of a failed fold). The entries are those the parent's
    Folds line names that are open in the spec; one that is not named, not open or of another spec is left."""
    named = _named(body, spec)
    if not named:
        return [], None
    try:
        read = sp.read_spec(runner, spec, vault)
        open_ids = {e.id for e in sp.open_entries(read.body)}
    except Refusal as r:
        return [], r.reason_code
    todo = [f for f in named if f in open_ids]
    if not todo:
        return [], None
    doc = {"transition": "fold", "parent": f"task/{parent}", "spec": f"spec/{spec}", "entries": todo,
           "reason": "the parent's Folds line names it and the fold had not landed"}
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = found_work.main(["entry", "--session", "plan", "--vault", vault], stdin=json.dumps(doc), runner=runner,
                               env=env)
    if code == 0:
        return todo, None
    match = _REASON_RE.search(out.getvalue() + err.getvalue())
    return [], match.group(1) if match else "unknown"


def _folded_text(runner, spec: str, parent: str, vault: str) -> str:
    try:
        text = found_work.list_entries(f"spec/{spec}", runner, folded_into=f"task/{parent}", vault=vault)
    except found_work.Refusal as r:
        raise _refused(r.reason_code, "the folded entries could not be read; run this step again")
    return text if text.startswith("entries:") else ""


def _unadapted(runner, spec: str, parent: str, vault: str) -> list[str]:
    """The `unadapted:` and `unadapted-check-failed:` lines for the parent, from spec_adapt.py's read-only listing."""
    import spec_adapt  # deferred: spec_adapt reaches plan_write, which imports this module

    try:
        numbers = spec_adapt.read_adaptation(runner, spec, parent, [], vault)["not-adapted"]
    except Refusal as r:
        return [f"unadapted-check-failed: {r.reason_code}"]
    return [f"unadapted: {', '.join(str(n) for n in numbers)}"] if numbers else []


def _decide(runner, env, args, out_dir: Path) -> _Outcome:
    name = args.parent.removeprefix("task/")
    if not gather._shape_ok(name):
        raise _refused("invalid-name", "pass a parent name made of letters, digits, '.', '_', '-' and '/'")
    vault, sidecar, body = _find_parent(runner, name)
    if PARENT_LABEL not in gather._labels(sidecar):
        raise _refused("not-a-slice-parent", "plan a task that carries the craft/slice-parent label")
    if sidecar.get("status") not in sp.OPEN_STATUSES:
        raise _refused("status-not-open", "a parent that is done, dropped or superseded is not planned")
    spec = _spec_name(sidecar)
    try:
        read = sp.read_spec(runner, spec, vault)
    except Refusal as r:
        raise _refused(r.reason_code, "name a spec record that exists in exactly one vault")
    if read.sidecar.get("status") != "ready":
        raise _refused("spec-not-ready", "only a ready spec is planned; run /craft:gauntlet until it is")
    labels = gather._labels(sidecar)
    if WRITING_LABEL in labels:
        interrupted = safe(str(labels[WRITING_LABEL]))[:60]
        raise _refused("write-interrupted", f"run {interrupted} began writing this plan and did not finish; resume it "
                       f"with /craft:resume {interrupted}, then plan task/{name} again")
    outcome = "pending" if PENDING_LABEL in labels else "stop" if AWAITING_LABEL in labels else "design"
    if outcome == "design" and (_has_plan_sections(body) or _has_children(runner, vault, name)):
        raise _refused(
            "already-planned", f"this parent is already planned and approved; continue with /craft:execute task/{name}"
        )
    covers, partial = _ids(body, "Covers"), _ids(body, "Partially covers")
    criteria = _criteria(read.body, covers)
    agent_file, repo_name = _repo_files(args.repo, read.body)
    bar = _migration_bar(read.body, agent_file, repo_name)
    maturity = _maturity(read.body, agent_file)
    title = gather.sanitize_title(str(sidecar.get("title", name)))
    hits = _hits(runner, title)
    folded, fold_failure = _fold(runner, env, spec, name, vault, body)
    inputs = {
        "parent": name, "title": title, "spec": spec, "value_claim": safe(sp._field(body, "Value claim") or ""),
        "covers": covers, "partial_covers": partial,
        "enumerated_states": _lines(sp._section_text(body, STATES_HEADING)), "criteria": criteria,
        "open_questions": _lines(sp._section_text(read.body, sp.OPEN_QUESTIONS_HEADING)),
        "folded_entries": _folded_text(runner, spec, name, vault), "migration_bar": bar, "maturity": maturity,
        "hits": hits, "members": workspace_members(args.repo),
    }
    if outcome == "design" and not args.gather:
        path = out_dir / PRIOR_ART_FILE
        sp.write_json_atomically(str(path), {key: inputs[key] for key in PRIOR_ART_KEYS})
    else:
        path = out_dir / INPUTS_FILE
        sp.write_json_atomically(str(path), inputs)
        outcome = "gathered" if args.gather else outcome
    lines = [f"inputs: {path}"]
    if folded:
        lines.append(f"folded: {', '.join(folded)}")
    if fold_failure:
        lines += [f"fold-failed: {fold_failure}", f"fold-entries: {', '.join(_named(body, spec))}"]
    lines += _unadapted(runner, spec, name, vault)
    return _Outcome(outcome, *lines)


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--parent", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--repo")
    ap.add_argument("--vault")
    ap.add_argument("--gather", action="store_true")
    return ap.parse_args(argv)


def main(argv: list[str], runner=None, env=None) -> int:
    runner = runner or gather.lore_runner
    env = os.environ if env is None else env
    try:
        args = _parse(argv)
        out_dir = Path(args.dir)
        if not out_dir.is_dir():
            raise Refusal("--dir must be an existing directory", "invalid-arguments", 2)
        try:
            outcome = _decide(runner, env, args, out_dir)
        except Refusal as r:
            if r.exit_code == 2 and r.reason_code in ("invalid-arguments", "unsafe-output"):
                raise
            outcome = _refused(r.reason_code, "correct the record the code names and run this step again")
        except _Outcome as done:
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
