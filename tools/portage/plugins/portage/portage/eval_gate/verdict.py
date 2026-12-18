"""Aggregate case results into a push decision and a pull-request section.

``verdict(state)`` reads ``<state>/plan.json`` (shape in ``select``) and
``<state>/results/<case>.json`` (shape in ``run``) and decides push or stop.
``splice`` inserts or replaces the rendered section in a PR body. The state
directory goes through ``run.check_state`` (not a symlink, caller-owned, 0700);
``canary.json`` at the state root and ``runs/`` (raw runner output) are never read.

The section is built only from shape-validated case names, corpus paths and
grader names, and from the closed reason set (``run``'s plus ``no-result-recorded``
for a planned case with no usable result). Result fields outside that vocabulary
make the result unusable, i.e. ``no-result-recorded``; they are never echoed. ``cached`` is optional
(absent reads as false) and must be a boolean; a pass with ``cached`` true is listed as
``<case> — pass (cached)``.

Handoffs a caller depends on
----------------------------
Markers, each on its own line, wrapping the section::

    <!-- portage:eval-gate:start -->
    ## Eval gate
    ...
    <!-- portage:eval-gate:end -->

``portage eval-gate verdict --state <dir>`` stdout, in order:

1. the leading report line ``eval-gate: <outcome>`` with outcome one of ``passed``,
   ``failed``, ``not-run``, ``no-cases-mapped``, ``base-unresolved``,
   ``base-invalid``, ``mapping-invalid``, ``tree-dirty``, ``gate-error``;
2. ``persistent: <codes>`` — the sorted, comma-joined persistent reason codes among
   the not-run cases (``runner-missing``, ``harness-has-no-eval-runner``,
   ``runner-sandbox-unwritable``: nothing about the branch will change them), or
   ``persistent: none``. When the outcome is ``base-unresolved`` the line is
   ``persistent: base-unresolved`` (a repo with no resolvable base hits it on every
   push). ``case-removed-on-branch``, ``corpus-new-on-branch`` and ``corpus-paused`` are not persistent.
   ``persistent_reasons`` is the
   classification of reason codes;
3. ``ignored:`` lines for result files whose case is not in the plan, then one
   ``derived: <plugin_root> <case>: <file>, <file>, ...`` line per selected declared case (the plan entry's
   ``derived`` list, plugin-relative; a file that is not safe to print shows as ``#<position>``);
4. the marks, on every status that read the mappings (``cases-selected``, ``no-cases-mapped``):
   ``needs-merge-model: <plugin_root>/<case> — "<reason>"`` per entry of the plan's ``needs_merge_model``
   (or ``needs-merge-model: none``), then ``needs-merge-model changed: <plugin_root>/<case>
   (added|altered|removed) — "<reason>"`` per entry of ``mark_changes`` (no reason on removal; an
   added or altered mark says it takes effect once merged). A plan without either field reads as
   none and no changes; a malformed field makes the plan unusable (exit 2). The same lines end the section;
5. on exit 1, the failing cases with counts (``<case>: passed P, failed F, errored E``),
   ``state kept: <dir>``, per-run grader verdicts (``run N: <grader>=pass|fail ...``) and
   the sanctioned ways forward, or ``mapping-invalid: <file>: <fault>``; for ``tree-dirty``
   (exit 1) the one line telling the user to commit or stash and push again, and for ``base-invalid`` (exit 1)
   ``base-invalid: the base must not start with '-'``. Each failing case's
   counts line ends ``(model: <runner.model>)``; a push-tier failure on the push model (``runner.model``
   equals ``push_model``) adds a line telling the agent to ask the operator about a mark, never to add one;
6. the section, markers included.

The section is also written to ``<state>/eval-gate-section.md`` (the printed section
plus a final newline) so an agent that cannot redirect shell output can hand it to
``splice --state <dir>``. ``verdict --gate-error <step>`` reads no state; with
``--state`` it still writes the section file there.

At the merge tier (plan ``tier`` is ``merge``) a ``merge_only`` case that is not-run stops the
change too: exit 1, the report line ``merge-only-not-run: <cases>``, then one line per case naming its
not-run reason and the matching recovery (``timeout``: re-run the merge-tier gate; ``cost-cap``: raise the
case's ``max_cost_usd`` or merge by hand; ``runner-error`` and ``runs-errored``: re-run after the usage limit
resets, or merge by hand; ``head-moved``: re-plan at the current head; any other reason: merge by hand),
repeated in the section. A ``split_procedure`` case (its entry loads a branch file) stops the same way at the
merge tier, under the report line ``split-procedure-not-run: <cases>`` with the same per-case lines; a case
that is both is named under the split line only. Unlike a merge-only case, a split case in a corpus new on the
branch (``corpus-new-on-branch``) stops too, its line saying to land the corpus mapping first; one removed on
the branch (``case-removed-on-branch``) or in a paused corpus (``corpus-paused``) is exempt. A merge-only
case that can never run (``case-removed-on-branch``, ``corpus-new-on-branch``, ``corpus-paused``) is
reported as on push and does not stop the change. A not-run core case
still lets the change through, as on push.

At every tier a case not-run ``could-not-sign-in`` (the eval runner could not authenticate, as inside an agent
session's sandbox, which hides the operator's sign-in) stops the change: exit 1, the report line
``could-not-sign-in: <cases>`` with one line per case saying to run the gate from a terminal on this host, repeated
in the section. Such a case is named under that line only, never also as merge-only or split-procedure.

Exit codes: 0 push, 1 stop, 2 usage, unusable state directory/plan, an OS error reading or writing, or a marker fault.
A fault writing the section file never turns a decided stop into 2: with a stop decided the
fault goes to stderr, the section is still printed and the exit code stays 1.

``portage eval-gate splice --body-file <f> (--state <dir> | --section-file <f>)
[--out <path>]`` prints the body with the section appended (no section in the body) or
replacing the existing one, byte-for-byte elsewhere; with ``--out`` it writes the body to
that file instead of stdout. A start marker without an end marker, an end before a start,
or more than one section in the body (or a section file without exactly one marker pair)
exits 2 and writes nothing.
"""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from portage.eval_core.mapping import CASE_NAME, MODEL_ID, NEEDS_MERGE_MODEL, derived_names, valid_corpus_path
from .select import TIERS
from portage.eval_core.run import NO_RUNNER, NOT_SIGNED_IN, RUNNER_MISSING

from .run import (
    CASE_REMOVED,
    CORPUS_NEW,
    CORPUS_PAUSED,
    HEAD_MOVED,
    SANDBOX_UNWRITABLE,
    RunRefused,
    check_state,
    atomic_write,
)

START_MARKER = "<!-- portage:eval-gate:start -->"
END_MARKER = "<!-- portage:eval-gate:end -->"
SECTION_FILE = "eval-gate-section.md"
NO_RESULT = "no-result-recorded"
MERGE_ONLY_NOT_RUN = "merge-only-not-run"
SPLIT_NOT_RUN = "split-procedure-not-run"
STOP_LINES = (MERGE_ONLY_NOT_RUN, SPLIT_NOT_RUN, NOT_SIGNED_IN)
SIGN_IN_RECOVERY = ("run the eval gate from a terminal on this host (outside any agent session), "
                    "then push or merge again")

UNRUNNABLE = (CASE_REMOVED, CORPUS_NEW, CORPUS_PAUSED)

PERSISTENT = (NO_RUNNER, RUNNER_MISSING, SANDBOX_UNWRITABLE)

REASONS = {
    "harness-has-no-eval-runner": "this harness has no eval runner",
    "runner-missing": "the eval runner binary was not found on this machine",
    "timeout": "the runner was killed at its time limit before scoring enough runs",
    "cost-cap": "the runner stopped at its cost ceiling before scoring enough runs",
    "runner-error": "the runner failed",
    NOT_SIGNED_IN: ("the eval runner could not sign in, so no run was scored; run the gate from a "
                    "terminal on this host, outside any agent session"),
    "runs-errored": "too many runs errored to reach a verdict",
    SANDBOX_UNWRITABLE: (
        "the eval runner on this machine cannot write inside its sandbox, so no case was "
        "scored; set `PORTAGE_EVAL_RUNNER` to a runner build that can write, or wait for "
        "a fixed runner"
    ),
    CASE_REMOVED: "the branch removes this case; it was not run — review the removal",
    CORPUS_NEW: ("this corpus is new on the branch, so its runner grants are unreviewed and its "
                 "cases were not run — review the grants"),
    CORPUS_PAUSED: "this corpus's evals are paused by the operator, so its cases were not run",
    HEAD_MOVED: ("the repo's head or a tracked file changed after the plan was made, so the case "
                 "was not run"),
    NO_RESULT: "no usable result was recorded for this case",
}

_STEP = re.compile(r"^[a-z][a-z0-9-]{0,31}\Z")
_GRADER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_STATUSES = ("cases-selected", "no-cases-mapped", "base-unresolved", "base-invalid", "mapping-invalid",
             "tree-dirty", "gate-off")

GATE_OFF = ("The eval gate is off for this group, so no cases were run. To run it for one PR, use "
            "`portage eval-gate plan --repo <path> --opt-in`.")

BASE_INVALID = "the base must not start with '-'"

TREE_DIRTY = ("the working tree has uncommitted changes to tracked files; the gate grades committed "
              "prose — commit or stash, then push again")


_CHANGES = ("added", "altered", "removed")
_MARK_KEYS = {"plugin_root", "case", "reason"}
_CHANGE_KEYS = {"plugin_root", "case", "change", "reason"}


class Fault(Exception):
    """Usage, state or marker fault — exit 2."""


def persistent_reasons(reasons) -> list[str]:
    """The persistent codes among ``reasons``, sorted and de-duplicated."""
    return sorted({r for r in reasons if r in PERSISTENT})


def _safe(text: object, limit: int = 300) -> str:
    return "".join(c for c in str(text) if c.isprintable())[:limit]


def _safe_fault(text: object, limit: int = 300) -> str:
    return re.sub(r"[^A-Za-z0-9 ._/'#,()-]", "", str(text))[:limit]


def one_line(exc: BaseException) -> str:
    return _safe(" ".join(str(exc).split()))


def _corpus(root: object) -> str:
    if isinstance(root, str) and root and valid_corpus_path(root):
        return root
    return "<invalid-corpus-path>"


def _model(model: object, fallback: str | None = "<unknown-model>") -> str | None:
    return model if isinstance(model, str) and MODEL_ID.match(model) else fallback


def _count(doc: dict, key: str) -> int:
    v = doc.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise ValueError(key)
    return v


def _usable(doc: object, case: str) -> dict | None:
    """The result reduced to its closed vocabulary, or None when it is not trustworthy."""
    try:
        if doc["case"] != case or doc["verdict"] not in ("pass", "fail", "not-run"):
            return None
        reason = doc["reason"]
        if doc["verdict"] == "not-run":
            if reason not in REASONS or reason == NO_RESULT:
                return None
        elif reason is not None:
            return None
        runs = []
        for run in doc["runs"]:
            graders = [
                {"name": g["name"] if _GRADER.match(g["name"]) else "<invalid-grader-name>",
                 "passed": g["passed"] is True}
                for g in run["graders"]
                if isinstance(g["name"], str)
            ]
            runs.append(graders)
        cached = doc.get("cached", False)
        if not isinstance(cached, bool):
            return None
        return {"verdict": doc["verdict"], "reason": reason, "runs": runs, "cached": cached,
                "passed": _count(doc, "passed"), "failed": _count(doc, "failed"),
                "errored": _count(doc, "errored")}
    except (KeyError, TypeError, ValueError):
        return None


def _read_regular(path: Path) -> object:
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _load_plan(state: Path) -> dict:
    try:
        plan = json.loads((state / "plan.json").read_text())
        status = plan["status"]
        cases = plan["cases"]
        if status not in _STATUSES or not isinstance(cases, list):
            raise ValueError("unknown status or cases")
        for c in cases:
            if not isinstance(c["case"], str) or not CASE_NAME.match(c["case"]):
                raise ValueError(f"case name {_safe(c['case'], 60)!r} must match {CASE_NAME.pattern}")
            if not isinstance(c["plugin_root"], str):
                raise ValueError(f"plugin_root of case {c['case']!r} must be a string")
            derived = c.get("derived")
            if "derived" in c and not (isinstance(derived, list) and all(isinstance(f, str) for f in derived)):
                raise ValueError(f"derived of case {c['case']!r} must be a list of strings")
        _check_marks(plan.get("needs_merge_model", []), "needs_merge_model", _MARK_KEYS)
        _check_marks(plan.get("mark_changes", []), "mark_changes", _CHANGE_KEYS)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Fault(f"plan.json unusable: {_safe(e)}") from e
    return plan


def _check_marks(items: object, field: str, keys: set[str]) -> None:
    """Each entry's shape re-checked against the loader's; messages never carry the offending value."""
    if not isinstance(items, list):
        raise ValueError(f"{field} must be a list")
    for n, m in enumerate(items):
        where = f"{field}[{n}]"
        if not isinstance(m, dict) or set(m) != keys:
            raise ValueError(f"{where} must be an object with keys {sorted(keys)}")
        if not isinstance(m["case"], str) or not CASE_NAME.match(m["case"]):
            raise ValueError(f"{where}.case must match {CASE_NAME.pattern}")
        if not isinstance(m["plugin_root"], str) or not valid_corpus_path(m["plugin_root"]):
            raise ValueError(f"{where}.plugin_root is not a valid corpus path")
        removal = False
        if "change" in keys:
            if m["change"] not in _CHANGES:
                raise ValueError(f"{where}.change must be one of {list(_CHANGES)}")
            removal = m["change"] == "removed"
        if removal:
            if m["reason"] is not None:
                raise ValueError(f"{where}.reason must be null on removal")
        elif not isinstance(m["reason"], str) or not NEEDS_MERGE_MODEL.match(m["reason"]):
            raise ValueError(f"{where}.reason must match {NEEDS_MERGE_MODEL.pattern}")


def _mark_target(m: dict) -> str:
    target = f"{m['plugin_root']}/{m['case']}" if m["plugin_root"] else m["case"]
    return f"`{target}`"


def _marks_lines(plan: dict) -> list[str]:
    """The ``needs-merge-model`` lines; plan fields are already shape-checked by ``_load_plan``."""
    marks = plan.get("needs_merge_model", [])
    out = ([f"needs-merge-model: {_mark_target(m)} \u2014 \"{m['reason']}\"" for m in marks]
           or ["needs-merge-model: none"])
    for m in plan.get("mark_changes", []):
        line = f"needs-merge-model changed: {_mark_target(m)} ({m['change']})"
        if m["change"] != "removed":
            line += f" \u2014 \"{m['reason']}\"; takes effect once merged"
        out.append(line)
    return out


def _derived_lines(plan: dict) -> list[str]:
    """One ``derived:`` line per selected declared case; the files are named only through ``derived_names``."""
    return [f"derived: {_corpus(c.get('plugin_root'))} {c['case']}: "
            + derived_names(c["derived"])
            for c in plan["cases"] if "derived" in c]


def _collect(state: Path, plan: dict) -> tuple[list[dict], list[str], int]:
    """Per planned case its usable result (or None); ignored valid names; invalid-name count."""
    results_dir = state / "results"
    planned = {c["case"] for c in plan["cases"]}
    found: dict[str, dict | None] = {}
    ignored: list[str] = []
    invalid = 0
    try:
        is_dir = stat.S_ISDIR(os.lstat(results_dir).st_mode)
    except OSError:
        is_dir = False
    names = sorted(p.name for p in results_dir.iterdir()) if is_dir else []
    for name in names:
        if not name.endswith(".json") or name.startswith("."):
            continue
        case = name[: -len(".json")]
        if not CASE_NAME.match(case):
            invalid += 1
        elif case not in planned:
            ignored.append(case)
        else:
            found[case] = _usable(_read_regular(results_dir / name), case)
    rows = []
    for c in plan["cases"]:
        res = found.get(c["case"])
        runner = c.get("runner") if isinstance(c.get("runner"), dict) else {}
        rows.append({"case": c["case"], "corpus": _corpus(c.get("plugin_root")),
                     "model": _model(runner.get("model")), "push_model": _model(c.get("push_model"), None),
                     "merge_model": _model(c.get("merge_model"), None),
                     "grants": c.get("new_runner_grants") is True,
                     "merge_only": c.get("merge_only") is True,
                     "split": c.get("split_procedure") is True,
                     "result": res or {"verdict": "not-run", "reason": NO_RESULT, "runs": [],
                                       "passed": 0, "failed": 0, "errored": 0}})
    return rows, ignored, invalid


def _wrap(lines: list[str]) -> str:
    return "\n".join([START_MARKER, "## Eval gate", "", *lines, END_MARKER])


def _bullets(items: list[str]) -> list[str]:
    return [f"- {i}" for i in items]


def _grants_lines(plan: dict, rows: list[dict]) -> list[str]:
    corpora = sorted({r["corpus"] for r in rows if r["grants"]})
    if not corpora and plan.get("new_runner_grants") is True:
        corpora = ["<unspecified>"]
    if not corpora:
        return []
    names = ", ".join(f"`{c}`" for c in corpora)
    return ["", f"new-runner-grants: the branch authors the runner permissions for {names}; "
                "review them before merging."]


def _extras(plan, rows, ignored, invalid) -> list[str]:
    out = _grants_lines(plan, rows)
    if ignored:
        out += ["", "Ignored results for cases not in the plan: " + ", ".join(f"`{c}`" for c in ignored)]
    if invalid:
        out += ["", f"Ignored {invalid} result file(s) with an invalid name."]
    return out


def _pending_line(plan: dict) -> list[str]:
    pending = plan.get("merge_only_pending")
    if (plan.get("tier") == "push" and isinstance(pending, int) and not isinstance(pending, bool)
            and pending > 0):
        return [f"{pending} merge-only case(s) touched by this change will run before merge."]
    return []


def _tier_lines(plan: dict) -> list[str]:
    if plan.get("tier") not in TIERS:
        return []
    return [f"Tier: {plan['tier']}.", *_pending_line(plan)]


def _pass_item(row: dict) -> str:
    cached = " — pass (cached)" if row["result"]["cached"] else ""
    return f"`{row['case']}`{cached} (model: {row['model']})"


def _not_run_items(rows: list[dict]) -> list[str]:
    return [f"`{r['case']}` — `{r['result']['reason']}`: {REASONS[r['result']['reason']]}"
            for r in rows if r["result"]["verdict"] == "not-run"]


def _stop_recovery(reason: str) -> str:
    if reason == "timeout":
        return "the runs split and the budget ran out; re-run the merge-tier gate"
    if reason == "cost-cap":
        return "the case hit its own cost ceiling; raise its `max_cost_usd` or merge by hand"
    if reason == NOT_SIGNED_IN:
        return SIGN_IN_RECOVERY
    if reason in ("runner-error", "runs-errored"):
        return "re-run after the usage limit resets, or merge by hand"
    if reason == HEAD_MOVED:
        return "re-plan at the current head"
    if reason == CORPUS_NEW:
        return "the corpus is new on the branch; land the corpus mapping first, then re-plan"
    return f"{REASONS[reason]}; merge by hand"


def _stop_lines(rows: list[dict]) -> list[str]:
    return [f"{r['case']}: {r['result']['reason']} — {_stop_recovery(r['result']['reason'])}"
            for r in rows]


def _counts(row: dict) -> str:
    res = row["result"]
    return f"passed {res['passed']}, failed {res['failed']}, errored {res['errored']} (model: {row['model']})"


def _failure_details(rows: list[dict], state: Path, push_tier: bool) -> list[str]:
    out = []
    for r in rows:
        res = r["result"]
        if res["verdict"] != "fail":
            continue
        out.append(f"{r['case']}: {_counts(r)}")
        for i, graders in enumerate(res["runs"], 1):
            verdicts = " ".join(f"{g['name']}={'pass' if g['passed'] else 'fail'}" for g in graders)
            out.append(f"  run {i}: {verdicts}".rstrip())
        if (push_tier and r["push_model"] is not None and r["model"] == r["push_model"]
                and r["push_model"] != r["merge_model"]):
            out.append(f"  {r['case']} failed on the push model ({r['model']}). If it passes on the merge "
                       "model, ask the operator whether to add a needs-merge-model mark (a mark takes "
                       "effect once it is on main); do not add one yourself.")
    out.append(f"state kept: {state}")
    out.append("Ways forward: fix the prose or the case on the branch, or re-run the gate. "
               "There is no override.")
    return out


def verdict(state: Path) -> tuple[int, list[str], str]:
    """Return ``(exit_code, report_lines, section)`` for the state directory."""
    state = Path(state)
    require_state(state)
    plan = _load_plan(state)
    status = plan["status"]

    if status == "gate-off":
        return 0, ["eval-gate: off", "persistent: none"], _wrap([GATE_OFF])
    if status == "mapping-invalid":
        bad = plan.get("mapping_invalid") if isinstance(plan.get("mapping_invalid"), dict) else {}
        file, fault = _corpus(bad.get("file")), _safe_fault(bad.get("fault", "unspecified"))
        if bad.get("revision") == "base":
            section = _wrap([f"The eval-case mapping `{file}` is invalid at the base revision, so no case "
                             "was selected. Fixing it on the branch will not clear this: the fix must "
                             "land on the base (or be pushed directly)."])
            way = ("The base revision's mapping is invalid; the fix must land on the base "
                   "(or be pushed directly), not on the branch; there is no override.")
        else:
            section = _wrap([f"The eval-case mapping `{file}` is invalid, so no case was selected. "
                             "The mapping must be fixed on the branch."])
            way = "The mapping must be fixed on the branch; there is no override."
        return 1, ["eval-gate: mapping-invalid", "persistent: none",
                   f"mapping-invalid: {file}: {fault}", way], section
    if status == "tree-dirty":
        return 1, ["eval-gate: tree-dirty", "persistent: none", TREE_DIRTY], _wrap(
            [f"The eval gate stopped the push: {TREE_DIRTY}."])
    if status == "base-invalid":
        return 1, ["eval-gate: base-invalid", "persistent: none", f"base-invalid: {BASE_INVALID}"], _wrap(
            [f"The eval gate stopped the push: {BASE_INVALID}; pass a branch name or a commit id."])
    if status == "base-unresolved":
        return 0, ["eval-gate: base-unresolved", "persistent: base-unresolved"], _wrap(
            ["The eval gate could not determine the changed files (the base ref did not resolve), "
             "so it selected no cases."])
    if status == "no-cases-mapped" or not plan["cases"]:
        pending = _pending_line(plan)
        marks = _marks_lines(plan)
        return 0, ["eval-gate: no-cases-mapped", "persistent: none", *marks], _wrap(
            ["No eval cases are mapped to this change.", *([""] + pending if pending else []), "", *marks])

    rows, ignored, invalid = _collect(state, plan)
    marks = _marks_lines(plan)
    failed = [r for r in rows if r["result"]["verdict"] == "fail"]
    notrun = [r for r in rows if r["result"]["verdict"] == "not-run"]
    persistent = persistent_reasons(r["result"]["reason"] for r in notrun)
    merge_tier = plan.get("tier") == "merge"
    unsigned = [r for r in notrun if r["result"]["reason"] == NOT_SIGNED_IN]
    unrun_split = ([r for r in notrun if r["split"] and r["result"]["reason"] not in (CASE_REMOVED, CORPUS_PAUSED)
                    and r not in unsigned] if merge_tier else [])
    unrun_merge_only = ([r for r in notrun if r["merge_only"] and not r["split"]
                         and r["result"]["reason"] not in UNRUNNABLE and r not in unsigned] if merge_tier else [])
    outcome = "failed" if failed else "not-run" if notrun else "passed"
    report = [f"eval-gate: {outcome}", f"persistent: {','.join(persistent) or 'none'}"]
    if ignored:
        report.append("ignored: " + ", ".join(ignored))
    if invalid:
        report.append(f"ignored: {invalid} result with an invalid name")
    report += _derived_lines(plan)
    report += marks
    if failed:
        report += _failure_details(rows, state, plan.get("tier") == "push")
    stops = [stop for stop in ((NOT_SIGNED_IN, None, unsigned),
                               (MERGE_ONLY_NOT_RUN, "merge-only", unrun_merge_only),
                               (SPLIT_NOT_RUN, "split-procedure", unrun_split)) if stop[2]]
    for line, _, unrun in stops:
        report.append(f"{line}: " + ", ".join(r["case"] for r in unrun))
        report += [f"  {ln}" for ln in _stop_lines(unrun)]

    body: list[str] = []
    if failed:
        body += ["Failed — the gate stopped the push.", ""]
        body += _bullets([f"`{r['case']}`: {_counts(r)}" for r in failed])
    passed = [r for r in rows if r["result"]["verdict"] == "pass"]
    if not failed and not notrun:
        reused = sum(1 for r in passed if r["result"]["cached"])
        ran = f"{len(passed)} eval case(s) ran and passed" if not reused else (
            f"{len(passed)} eval case(s) passed, {reused} reused from the cache")
        body += [f"Passed — {ran}.", ""]
        body += _bullets([_pass_item(r) for r in passed])
    elif passed:
        body += ["", "Passed:", ""] if failed else ["Some cases passed:", ""]
        body += _bullets([_pass_item(r) for r in passed])
    if notrun:
        body += ["", "Did not run:", ""] if body else ["Did not run — no verdict was reached for:", ""]
        body += _bullets(_not_run_items(rows))
    for line, kind, unrun in stops:
        names = ", ".join(f"`{r['case']}`" for r in unrun)
        body += ["", (f"Stopped — `{line}`: the eval runner could not sign in, so these cases did not "
                      f"run: {names}." if kind is None else
                      f"Stopped — `{line}`: a {kind} case must run before merge, and did not: {names}."), ""]
        body += _bullets(_stop_lines(unrun))
    tier = _tier_lines(plan)
    if tier:
        body += ["", *tier]
    body += _extras(plan, rows, ignored, invalid)
    body += ["", *marks]
    return (1 if failed or stops else 0), report, _wrap(body)


def render_gate_error(step: str) -> str:
    if not _STEP.match(step):
        raise Fault(f"gate-error step {_safe(step, 40)!r} must match {_STEP.pattern}")
    return _wrap([f"The eval gate errored at step `{step}`, so no eval verdict was produced. "
                  "Re-run the gate."])


def require_state(state: Path) -> None:
    try:
        check_state(Path(state))
    except RunRefused as e:
        raise Fault(str(e)) from e


def write_section_file(state: Path, section: str) -> None:
    state = Path(state)
    require_state(state)
    atomic_write(state / SECTION_FILE, section + "\n")


def _span(text: str) -> tuple[int, int] | None:
    """The ``[start, end)`` span of the single section in ``text``; None when there is none."""
    starts, ends = text.count(START_MARKER), text.count(END_MARKER)
    if starts == 0 and ends == 0:
        return None
    if starts != 1 or ends != 1:
        raise Fault(f"expected one eval-gate section, found {starts} start and {ends} end marker(s)")
    a, b = text.index(START_MARKER), text.index(END_MARKER)
    if b < a:
        raise Fault("eval-gate end marker precedes its start marker")
    return a, b + len(END_MARKER)


def splice(body: str, section: str) -> str:
    """``body`` with ``section`` inserted (appended) or replacing the existing one."""
    if _span(section) is None:
        raise Fault("section has no eval-gate markers")
    section = section[slice(*_span(section))]
    span = _span(body)
    if span is None:
        return section + "\n" if not body.strip() else body.rstrip("\n") + "\n\n" + section + "\n"
    return body[: span[0]] + section + body[span[1]:]
