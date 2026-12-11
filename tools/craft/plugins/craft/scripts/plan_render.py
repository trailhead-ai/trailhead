#!/usr/bin/env python3
"""Plan render: the message the operator reads at the plan stop. It writes nothing.

    plan_render.py --repo R --run RUNID --step stop --spec P [--vault V]

The run engine runs it as the `render` script of the plan's ask step (the argv above, the vault being the vault
root the run's events live in) and shows its whole stdout as the ask's message. `P` is the slice parent's task name
and must be the one the run was opened for. Everything shown is read from the parent and its child tasks in the
records, from the files the run's own steps stored and from the search count the worker guard writes
(`worker_guard.search_count`); no worker writes any of it. Sections, in this order, each
left out when it has nothing to show:

    What just happened          the step the run came from, when it failed or changed something (`render_notice`).
    Blocking approval           first: council-pending, each Critical with no disposition, each unanswered question.
    Planned tasks               each child task, numbered, with the one line of what it delivers.
    Prior-art survey            one line, when the run's latest prior-art attempt ran no search the guard allowed
                                (no count line, or no count file), so the plan was designed with no prior art.
                                A run whose prior-art step never started shows none.
    Calls the worker made alone each `D<n>` with the worker's choice and reasoning, marked as the worker's own.
    Council Criticals           each `C<n>` with who raised it and its disposition or `none yet`.
    Lowered by the council      each reviewer Critical the latest pass lowered, with the council's reason.
    Parked questions            each `Q<n>` with its options, costs and recommendation, and its answer once given.
    Narrowing                   the parent's `**Narrowed:**` line.
    Your choices                the replies the stop takes (below).

Worker text is made one safe line (slice_render.plain), so no field can add a line that begins `- C<n>. `: only a
Critical's own line does, which is what plan_dispose.py's `shown_ids` reads.

The replies, by answer kind (the engine routes each to its step):

    approve       no words. Refused while anything blocks approval.
    reply         the operator's whole message, in the grammar of plan_reply.py: one line each `C<n> accept|dispute|fix:
                  <words>` (listed only while a Critical is open), `Q<n>: <words>` (only while a question is parked)
                  and `D<n>: <words>` (only while a call was made alone); any other line is a change to the plan.
                  A refused reply's notice lists every problem line.
    council       no words; listed while the plan is council-pending and after a revision-scope council pass (the
                  latter described as a full re-review). Runs a full-scope council review.
    stop          ends the run and changes nothing.

A line after the notice names the spec's change-history entries the slice has not adapted to by number and points at
`/craft:adapt`, or says the check could not be made; the plan stop acts on neither. They are read from the
`unadapted` and `unadapted-check-failed` fields the run's prepare step stored, and the line is left out when there
is nothing to say.

Pure renderers (`render_stop`, `render_notice`) take what they show as arguments; `main` gathers it.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import council_inputs  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import plan_approve  # noqa: E402
import plan_council  # noqa: E402
import plan_reply  # noqa: E402
import plan_steps  # noqa: E402
import plan_write  # noqa: E402
import run_dir  # noqa: E402
import worker_guard  # noqa: E402
import slice_steps as steps  # noqa: E402
import spec_parts as sp  # noqa: E402
from slice_render import RenderError, plain  # noqa: E402

PROG = "plan_render.py"
STOP_STEPS = ("stop",)
HEAD_NOTICE = "What just happened"
HEAD_BLOCKERS = "Blocking approval"
HEAD_TASKS = "Planned tasks"
HEAD_SURVEY = "Prior-art survey"
HEAD_CALLS = "Calls the worker made alone"
HEAD_CRITICALS = "Council Criticals"
HEAD_DOWNGRADES = "Lowered by the council"
HEAD_QUESTIONS = "Parked questions"
HEAD_NARROWING = "Narrowing"
HEAD_CHOICES = "Your choices"
NOTICE_STEPS = ("council", "collect", "record", "approve", "dispose", "mark", "apply")
COUNCIL_STEPS = ("council", "collect", "record")


def _ids(fields: dict, key: str) -> list[str]:
    return [i for i in ", ".join(fields.get(key, [])).split(", ") if i]


def _first(fields: dict, key: str, default: str = "") -> str:
    return plain(fields[key][0]) if fields.get(key) else default


def _edited(line: str) -> str:
    """One `edited: <fields> | <title>` line as `"<title>" (<fields>)`: quoted, so titles holding `;` or `,` cannot
    run together."""
    names, _, title = line.partition(" | ")
    quoted = '"' + plain(title).replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f"{quoted} ({plain(names)})"


def _written(revised: dict, kind: str) -> int:
    return sum(1 for w in revised.get("write", []) if w.startswith(f"{kind} |"))


def render_notice(step: str, outcome: str, fields: dict, revised: dict | None = None) -> list[str]:
    """The lines saying what the step the run came from did, when it failed or changed something. `revised` is the
    apply step's stored fields when a revision that changed the plan's tasks came before this council step."""
    if step == "mark" and outcome == "refused":
        remedy = _first(fields, "remedy")
        return [f"Your reply was not applied ({_first(fields, 'reason-code', outcome)}). Nothing was changed."
                + (f" {remedy}" if remedy else "")]
    if step == "apply" and outcome in ("refused", "stale"):
        code = _first(fields, "reason-code", outcome)
        remedy = _first(fields, "remedy") or _first(fields, "changed")
        return [f"The revision stopped at the apply step ({code}). No task was changed and the plan stays "
                f"council-pending: revise again or run the council again.{' ' + remedy if remedy else ''}"]
    if step == "apply" and outcome == "unchanged":
        parts = [f"answered {', '.join(_ids(fields, 'answered'))}" if fields.get("answered") else "",
                 f"overridden {', '.join(_ids(fields, 'overridden'))}" if fields.get("overridden") else "",
                 f"the reviser says it resolves {', '.join(_ids(fields, 'criticals'))} (that is its claim: a "
                 f"Critical stays open until you disposition it)" if fields.get("criticals") else ""]
        said = "; ".join(p for p in parts if p)
        applied = f"Your revision was applied{': ' + said if said else ''}."
        if fields.get("edited"):
            return [f"{applied} It edited {'; '.join(_edited(e) for e in fields['edited'])}. The council did not run "
                    f"because no task was added, removed or re-linked."]
        return [f"{applied} No task changed, so the council did not run."]
    if step in COUNCIL_STEPS and outcome in ("refused", "stale") and revised is not None:
        code = _first(fields, "reason-code", outcome)
        remedy = _first(fields, "remedy") or _first(fields, "changed")
        counts = (f"{_written(revised, 'create-child')} created, {_written(revised, 'update-child')} updated, "
                  f"{_written(revised, 'drop-child')} removed")
        return [f"The council run stopped at the {step} step ({code}) after your revision changed the plan's tasks "
                f"({counts}). The council steps only read the plan and append a review, so choose council to run "
                f"the council again.{' ' + remedy if remedy else ''}"]
    if step in COUNCIL_STEPS and outcome in ("refused", "stale"):
        code = _first(fields, "reason-code", outcome)
        remedy = _first(fields, "remedy") or _first(fields, "changed")
        return [f"The council run stopped at the {step} step ({code}). No task was changed: the council steps only "
                f"read the plan and append a review.{' ' + remedy if remedy else ''}"]
    if step == "record" and outcome == "recorded":
        parts = [f"new Critical: {', '.join(_ids(fields, 'critical'))}" if fields.get("critical") else "",
                 f"carried forward: {', '.join(_ids(fields, 'carried'))}" if fields.get("carried") else ""]
        extra = "; ".join(p for p in parts if p)
        return [f"The council review was recorded{': ' + extra if extra else ''}."]
    if step == "approve" and outcome == "refused":
        reasons = []
        codes = fields.get("reason-code", [])
        if "council-pending" in codes:
            reasons.append("the plan is council-pending")
        if "council-not-recorded" in codes:
            reasons.append("the council has not reviewed the plan")
        crits = _ids(fields, "critical")
        if crits:
            reasons.append(f"{', '.join(crits)} {'has' if len(crits) == 1 else 'have'} no disposition")
        questions = _ids(fields, "question")
        for q in questions:
            reasons.append(f"{q} is unanswered")
        if "not-awaiting-approval" in codes:
            reasons.append("the plan is not waiting for approval")
        return [f"Approval was refused: {'; '.join(plain(r) for r in reasons) or 'see the blockers below'}."]
    if step == "dispose" and outcome == "disposed":
        return [f"Recorded against {c} ({t}): {d}" for c, t, d in zip(
            fields.get("critical", []), fields.get("title", []), fields.get("disposition", []))]
    if step == "dispose" and outcome == "refused":
        return ["Your reply was not recorded: nothing was written.", *(f"- {p}" for p in fields.get("problem", [])),
                f"Reply in this form: {plan_reply.FORM}"]
    if step == "dispose":
        return [f"Your reply was not recorded ({_first(fields, 'reason-code', outcome)}). "
                f"Reply in this form: {plan_reply.FORM}"]
    return []


NO_SEARCH_LINE = ("The prior-art survey ran no search the guard allowed, so this plan was designed with no prior "
                  "art.")


def _blockers(criticals: list[dict], questions: list[dict], pending: bool) -> list[str]:
    lines = []
    if pending:
        lines.append("- The plan is council-pending: a revision or a council review has not finished, and a "
                     "revision or council run clears it.")
    lines += [f"- {c['id']} has no disposition: {plain(c['title'])}" for c in criticals if c["disposition"] is None]
    lines += [f"- {q['id']} is unanswered: {plain(q['question'])}" for q in questions if q["answer"] is None]
    return lines


def _choices(open_critical: bool, pending: bool, has_questions: bool, has_calls: bool,
             revision_pass: bool) -> list[str]:
    out = ["- approve: hand the plan to execute (answer kind `approve`); refused while anything above blocks it",
           "- reply: send your whole message as one reply (answer kind `reply`), one line each:"]
    if open_critical:
        out.append(f"  - `{plan_reply.CRITICAL_FORM}` settles a Critical; `fix` also asks for the change")
    if has_questions:
        out.append("  - `Q<n>: <your words>` answers a parked question")
    if has_calls:
        out.append("  - `D<n>: <your words>` overrides a call the worker made alone")
    out.append("  - any other line is a change to the plan, in your own words")
    if pending:
        out.append("- council: run the council review again (answer kind `council`)")
    elif revision_pass:
        out.append("- council: run the full council review again (answer kind `council`)")
    out.append("- stop: end the run here and change nothing (answer kind `stop`)")
    return out


def _adapt_line(unadapted: list[str], check_failed: bool) -> str | None:
    if check_failed:
        return ("The check for spec changes this slice has not adapted to could not be made; planning goes on. "
                "Run /craft:adapt to check.")
    if not unadapted:
        return None
    word = "entry" if len(unadapted) == 1 else "entries"
    return (f"The spec has changes this slice has not adapted to (change-history {word} {', '.join(unadapted)}). "
            f"Run /craft:adapt to adapt it; planning does not.")


def render_stop(*, parent: str, title: str, tasks: list[dict], calls: list[dict], questions: list[dict],
                criticals: list[dict], downgrades: list[dict], narrowing: str | None, pending: bool,
                notice: list[str], revision_pass: bool, survey_ran_no_search: bool = False, unadapted: list[str] = (),
                adapt_check_failed: bool = False) -> str:
    out = [f"# Plan stop: {plain(title)}", "", f"Parent: task/{parent}", ""]
    if notice:
        out += [f"## {HEAD_NOTICE}", "", *(plain(n) for n in notice), ""]
    adapt = _adapt_line(list(unadapted), adapt_check_failed)
    if adapt:
        out += [adapt, ""]
    blocked = _blockers(criticals, questions, pending)
    if blocked:
        out += [f"## {HEAD_BLOCKERS}", "", "Approval is refused until these are settled:", "", *blocked, ""]
    out += [f"## {HEAD_TASKS}", "",
            *(f"{n}. {plain(t['title'])}: {plain(t['delivers'])}" for n, t in enumerate(tasks, 1)), ""]
    if survey_ran_no_search:
        out += [f"## {HEAD_SURVEY}", "", NO_SEARCH_LINE, ""]
    if calls:
        out += [f"## {HEAD_CALLS}", "", "The worker made these calls alone; you did not decide them. Override any "
                "you disagree with.", "",
                *(f"- {c['id']}. {plain(c['question'])} - the worker chose: {plain(c['choice'])} "
                  f"(reason: {plain(c['reasoning'])})" for c in calls), ""]
    out += [f"## {HEAD_CRITICALS}", ""]
    if criticals:
        out += [f"- {c['id']}. {plain(c['title'])} (raised by: {', '.join(plain(r) for r in c['raised_by'])}) - "
                f"disposition: {plain(c['disposition']) if c['disposition'] else 'none yet'}" for c in criticals]
    else:
        out.append("The council raised no Critical.")
    out.append("")
    if downgrades:
        out += [f"## {HEAD_DOWNGRADES}", "",
                *(f"- {plain(d['title'])} (raised by: {', '.join(plain(r) for r in d['raised_by'])}) - lowered "
                  f"from Critical: {plain(d['downgrade_reason'])}" for d in downgrades), ""]
    if questions:
        out += [f"## {HEAD_QUESTIONS}", ""]
        for q in questions:
            state = "unanswered" if q["answer"] is None else f"answered: {plain(q['answer'])}"
            out.append(f"- {q['id']}. {plain(q['question'])} ({state})")
            out += [f"  - option: {plain(o['option'])} (cost: {plain(o['cost'])})" for o in q["options"]]
            out.append(f"  - recommended: {plain(q['recommendation'])}")
        out.append("")
    if narrowing:
        out += [f"## {HEAD_NARROWING}", "", plain(narrowing), ""]
    open_critical = any(c["disposition"] is None for c in criticals)
    out += [f"## {HEAD_CHOICES}", "", *_choices(open_critical, pending, bool(questions), bool(calls), revision_pass)]
    return "\n".join(out) + "\n"


# -- gathering ----------------------------------------------------------------


def _notice(run: steps.Run) -> list[str]:
    came = steps.last_entered(run, NOTICE_STEPS)
    if came is None:
        return []
    stored = steps.read_json(run.root / plan_steps.RESULT_FILES[came], "result-missing")
    return render_notice(came, stored["outcome"], stored["fields"], _reshaping_apply(run) if came in COUNCIL_STEPS
                         else None)


def _reshaping_apply(run: steps.Run) -> dict | None:
    """The apply step's stored fields when it ran after the operator's latest answer and reshaped the plan."""
    answered = [e["seq"] for e in run.state.events if steps._kind(e) == "operator-answer"]
    applied = [e["seq"] for e in run.state.events if steps._kind(e) == "step-entered" and e["step"] == "apply"]
    if not applied or (answered and max(applied) < max(answered)):
        return None
    stored = steps.read_json(run.root / plan_steps.RESULT_FILES["apply"], "result-missing")
    return stored["fields"] if stored["outcome"] == "reshaped" else None


def _revision_pass(run: steps.Run) -> bool:
    """True when the run's latest council pass reviewed only a revision (its inputs file says so)."""
    path = run.root / council_inputs.INPUTS_FILE
    return path.is_file() and steps.read_json(path, "result-missing").get("scope") == "revision"


def _unadapted(run: steps.Run) -> tuple[list[str], bool]:
    """(the entry numbers the prepare step listed as not adapted to, whether its listing could not be read)."""
    path = run.root / plan_steps.RESULT_FILES["prepare"]
    fields = steps.read_json(path, "result-missing")["fields"] if path.is_file() else {}
    names = [n for line in fields.get("unadapted", []) for n in line.split(", ") if n]
    return names, "unadapted-check-failed" in fields


def _latest_prior_art_attempt(run: steps.Run) -> str | None:
    """The run-relative path of the highest-numbered prior-art worker attempt folder, or None when there is none."""
    found = []
    for path in (run.root / run_dir.STEPS_DIR).glob("*-prior-art/worker/attempt-*"):
        step = path.parent.parent.name.removesuffix("-prior-art")
        number = path.name.removeprefix("attempt-")
        if path.is_dir() and not path.is_symlink() and step.isdecimal() and number.isdecimal():
            found.append((int(step), int(number), path))
    return max(found)[2].relative_to(run.root).as_posix() if found else None


def _survey_ran_no_search(run: steps.Run) -> bool:
    """True when the latest prior-art attempt has no search in the guard's count file."""
    key = _latest_prior_art_attempt(run)
    return key is not None and worker_guard.search_count(run.root, key) == 0


def _tasks(runner, vault: str, parent: str) -> list[dict]:
    """The planned tasks: each child task that is not dropped."""
    tasks = []
    for child, status in sorted(found_work._children_of(runner, vault, parent)):
        if status == "dropped":
            continue
        record = plan_write._read_in(runner, vault, child)
        tasks.append({"name": child, "title": str(record.sidecar.get("title", child)),
                      "delivers": sp._field(record.body, "Delivers") or "(no delivers line)"})
    return tasks


def read_view(run: steps.Run, runner) -> dict:
    read = plan_write._read_parent(runner, run.spec)
    if not sp._section_text(read.body, plan_write.PLAN_HEADING):
        raise RenderError("the parent holds no plan section")
    calls, questions = plan_write.read_plan_calls(read.body)
    answers = plan_approve.read_answers(read.body)
    passes = plan_council.read_passes(read.body)
    unadapted, check_failed = _unadapted(run)
    return dict(
        parent=run.spec, title=str(read.sidecar.get("title", run.spec)),
        tasks=_tasks(runner, read.vault, run.spec), calls=calls,
        questions=[{**q, "answer": answers.get(q["id"])} for q in questions],
        criticals=plan_council.read_criticals(read.body),
        downgrades=[d for kind in ("important", "minor") for d in passes[-1][kind] if d["downgrade_reason"]]
        if passes else [],
        narrowing=sp._field(read.body, "Narrowed"),
        pending=plan_approve.PENDING_LABEL in gather._labels(read.sidecar), notice=_notice(run),
        revision_pass=_revision_pass(run), survey_ran_no_search=_survey_ran_no_search(run),
        unadapted=unadapted, adapt_check_failed=check_failed)


def _parse(argv: list[str]):
    class _P(argparse.ArgumentParser):
        def error(self, message):
            raise RenderError(message)

    ap = _P(prog=PROG, description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--step", required=True, choices=STOP_STEPS)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--vault")
    return ap.parse_args(argv)


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = steps.open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner, hostname=hostname)
        if run.spec != a.spec.removeprefix("task/"):
            raise RenderError("the run was opened for a different parent")
        text = render_stop(**read_view(run, runner))
    except Exception as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: render-failed", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
