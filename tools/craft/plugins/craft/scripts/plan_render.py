#!/usr/bin/env python3
"""Plan render: the message the operator reads at the plan stop. It writes nothing.

    plan_render.py --repo R --run RUNID --step stop --spec P [--vault V] [--full]

The run engine runs it as the `render` script of the plan's ask step (the argv above, the vault being the vault
root the run's events live in) and shows its whole stdout as the ask's message. `P` is the slice parent's task name
and must be the one the run was opened for. Everything shown is read from the parent and its child tasks in the
records, from the files the run's own steps stored, from the search count the worker guard writes
(`worker_guard.search_count`) and, for the recommended move and each Critical's recommendation, from the
`recommendation.json` the recommend worker wrote (shown as the worker's opinion, only what plan_recommend.judge lets
through). Sections, in this order, each left out when it has nothing to show (the first is always shown):

    Recommended next move       first, headed as the worker's opinion: the kind and the worker's reason, then the
                                reply line to send on a line of its own; or why no recommendation is available. It is
                                read from the recommend step's stored attempt made since the operator's latest answer
                                and judged against the plan as the records hold it now (plan_recommend.judge, given
                                the approve step's own blockers, plan_approve.blockers). Under each open Critical in
                                the Council Criticals section sits the worker's recommendation for it and its reply
                                line, or "no recommendation available".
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
    Given back to the spec      one `- F<n>: <reason>` line per follow-up entry the plan handed back, at the design or
                                at a revision.
    Your choices                the replies the stop takes (below).

The stop is also published as a page on the run's workspace (`stop_page.deliver`). The page opens with the
decision (the recommended move, what blocks approval, each open Critical with the worker's recommendation, each
unanswered question with its options and recommendation, the choices), then holds each planned task with what it
delivers, the calls the worker made alone, the Criticals grouped by disposition, the findings the council lowered,
every parked question with its options and costs, the narrowing and the prior-art note. The message printed is then
only that decision, the page link and a line naming the command that prints the full message above; each open
Critical keeps its `- C<n>. ` line and every answer kind keeps its reply line, so a reply is still checked against
what was shown. When no page can be published the message is a notice followed by the full message. `--full`
prints the full message and publishes nothing.

Worker text is made one safe line (slice_render.plain), so no field can add a line that begins `- C<n>. `: only a
Critical's own line does, which is what plan_dispose.py's `shown_ids` reads. A worker's reply line is shown indented
(it is never at the start of a line), and a Critical recommendation line begins `C<n>`, never `- C<n>. `.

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
import json
import os
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import council_inputs  # noqa: E402
import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import plan_approve  # noqa: E402
import plan_recommend  # noqa: E402
import plan_reply  # noqa: E402
import plan_steps  # noqa: E402
import plan_view  # noqa: E402
import plan_write  # noqa: E402
import run_dir  # noqa: E402
import worker_guard  # noqa: E402
import slice_steps as steps  # noqa: E402
import stop_page  # noqa: E402
from slice_render import RenderError, plain  # noqa: E402

PROG = "plan_render.py"
STOP_STEPS = ("stop",)
WORKER_LABEL = "the worker's opinion"
HEAD_MOVE = f"Recommended next move ({WORKER_LABEL})"
HEAD_NOTICE = "What just happened"
HEAD_BLOCKERS = "Blocking approval"
HEAD_TASKS = "Planned tasks"
HEAD_SURVEY = "Prior-art survey"
HEAD_CALLS = "Calls the worker made alone"
HEAD_CRITICALS = "Council Criticals"
HEAD_DOWNGRADES = "Lowered by the council"
HEAD_QUESTIONS = "Parked questions"
HEAD_NARROWING = "Narrowing"
HEAD_GIVEN_BACK = "Given back to the spec"
HEAD_CHOICES = "Your choices"
RECOMMEND_STEP = "recommend"
RECOMMENDATION_FILE = "recommendation.json"
MAX_RECOMMENDATION_BYTES = 1_000_000
MAX_REASON_CHARS = 300
NO_RECOMMENDATION = "no recommendation available"
RECORDED_AGAINST = "Recorded against "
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
        return [f"{RECORDED_AGAINST}{c} ({t}): {d}" for c, t, d in zip(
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


def _offers_council(pending: bool, revision_pass: bool) -> bool:
    return pending or revision_pass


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
    elif _offers_council(pending, revision_pass):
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


def _move_section(move: dict | None, unavailable: str) -> list[str]:
    out = [f"## {HEAD_MOVE}", ""]
    if move is None:
        return out + [f"No recommendation is available: {plain(unavailable)}.",
                      "Every choice is still listed under Your choices below.", ""]
    out += [f"Kind: {move['kind']}", f"Reason: {plain(move['reason'])}"]
    if move["reply"] is None:
        out.append(f"To take it, choose answer kind `{move['kind']}` (no words).")
    else:
        out += ["To take it, choose answer kind `reply` and send exactly this one line:", "", f"    {move['reply']}"]
    return out + [""]


def _critical_recommendation(line: str | None) -> list[str]:
    if line is None:
        return [f"  {NO_RECOMMENDATION}"]
    said = plan_reply.parse(line).criticals[0]
    return [f"  Recommendation, {WORKER_LABEL}: {said.verb} - {plain(said.words) or 'no reason given'}",
            f"      {line}"]


def _critical_line(c: dict) -> str:
    return (f"- {c['id']}. {plain(c['title'])} (raised by: {', '.join(plain(r) for r in c['raised_by'])}) - "
            f"disposition: {plain(c['disposition']) if c['disposition'] else 'none yet'}")


def _question_lines(q: dict) -> list[str]:
    state = "unanswered" if q["answer"] is None else f"answered: {plain(q['answer'])}"
    return [f"- {q['id']}. {plain(q['question'])} ({state})",
            *(f"  - option: {plain(o['option'])} (cost: {plain(o['cost'])})" for o in q["options"]),
            f"  - recommended: {plain(q['recommendation'])}"]


def render_stop(*, parent: str, title: str, tasks: list[dict], calls: list[dict], questions: list[dict],
                criticals: list[dict], downgrades: list[dict], narrowing: str | None, pending: bool,
                notice: list[str], revision_pass: bool, survey_ran_no_search: bool = False,
                unadapted: list[str] = (), adapt_check_failed: bool = False,
                move: dict | None = None, unavailable: str = "no recommendation was made",
                critical_lines: dict | None = None, given_back: list[dict] = ()) -> str:
    """`move` is the judged move ({kind, reason, reply}) or None, `unavailable` the plain reason there is none, and
    `critical_lines` {C<n>: the worker's recommendation line} for the Criticals whose line was kept."""
    critical_lines = critical_lines or {}
    out = [f"# Plan stop: {plain(title)}", "", f"Parent: task/{parent}", ""]
    out += _move_section(move, unavailable)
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
        for c in criticals:
            out.append(_critical_line(c))
            if c["disposition"] is None:
                out += _critical_recommendation(critical_lines.get(c["id"]))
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
            out += _question_lines(q)
        out.append("")
    if narrowing:
        out += [f"## {HEAD_NARROWING}", "", plain(narrowing), ""]
    if given_back:
        out += [f"## {HEAD_GIVEN_BACK}", "", "The plan handed these follow-ups back to the spec, where a later slice "
                "can take them up:", "", *(f"- {plain(g['entry'])}: {plain(g['reason'])}" for g in given_back), ""]
    open_critical = any(c["disposition"] is None for c in criticals)
    out += [f"## {HEAD_CHOICES}", "", *_choices(open_critical, pending, bool(questions), bool(calls), revision_pass)]
    return "\n".join(out) + "\n"


# -- the page ------------------------------------------------------------------

CRITICAL_GROUPS = ("open", "accepted-as-risk", "disputed", "fix requested")


def _move_items(move: dict | None, unavailable: str) -> list[str]:
    if move is None:
        return [f"{HEAD_MOVE}: No recommendation is available: {plain(unavailable)}.",
                "Every choice is still listed below."]
    head = f"{HEAD_MOVE}: {move['kind']} - {plain(move['reason'])}"
    if move["reply"] is None:
        return [head, f"To take it, choose answer kind `{move['kind']}` (no words)."]
    return [head, "To take it, choose answer kind `reply` and send exactly this one line:", f"    {move['reply']}"]


def _group_of(disposition: str | None) -> str:
    return plain(disposition).partition(":")[0].strip() if disposition else "open"


def _recommended(line: str | None) -> str:
    if line is None:
        return NO_RECOMMENDATION
    said = plan_reply.parse(line).criticals[0]
    return f"recommendation, {WORKER_LABEL}: {said.verb} - {plain(said.words) or 'no reason given'}"


def _critical_sections(criticals: list[dict], critical_lines: dict) -> list:
    if not criticals:
        return []
    rows = []
    for c in criticals:
        text = f"{c['id']}. {plain(c['title'])} (raised by: {', '.join(plain(r) for r in c['raised_by'])})"
        extra = _recommended(critical_lines.get(c["id"])) if c["disposition"] is None else plain(c["disposition"])
        rows.append(stop_page.Critical(f"{text} - {extra}", _group_of(c["disposition"])))
    rank = {g: n for n, g in enumerate(CRITICAL_GROUPS)}
    rows.sort(key=lambda r: rank.get(r.disposition, len(rank)))
    return [stop_page.CriticalSection(HEAD_CRITICALS, tuple(rows))]


def _question_section(questions: list[dict]) -> list:
    if not questions:
        return []
    return [stop_page.QuestionsSection(HEAD_QUESTIONS, tuple(
        stop_page.ParkedQuestion(
            f"{q['id']}. {plain(q['question'])} ({'unanswered' if q['answer'] is None else 'answered: ' + plain(q['answer'])})"
            f" - recommended: {plain(q['recommendation'])}",
            tuple(stop_page.Option(plain(o["option"]), plain(o["cost"])) for o in q["options"]))
        for q in questions))]


def page_model(*, parent: str, title: str, tasks: list[dict], calls: list[dict], questions: list[dict],
               criticals: list[dict], downgrades: list[dict], narrowing: str | None, pending: bool,
               notice: list[str], revision_pass: bool, survey_ran_no_search: bool = False,
               unadapted: list[str] = (), adapt_check_failed: bool = False,
               move: dict | None = None, unavailable: str = "no recommendation was made",
               critical_lines: dict | None = None, given_back: list[dict] = ()) -> stop_page.PageModel:
    """The stop as a page: the decision (the move, what blocks approval, each open Critical with the worker's
    recommendation, each unanswered question with its options, the choices), then the detail. The decision holds only
    what needs an answer; the open Critical lines keep the form the disposition writer reads."""
    critical_lines = critical_lines or {}
    items = [f"Parent: task/{parent}", *_move_items(move, unavailable)]
    said = [plain(n) for n in notice if not n.startswith(RECORDED_AGAINST)]
    if said:
        items += [f"{HEAD_NOTICE}:", *said]
    blocked = _blockers(criticals, questions, pending)
    if blocked:
        items += ["Approval is refused until these are settled:", *blocked]
    open_criticals = [c for c in criticals if c["disposition"] is None]
    if open_criticals:
        items.append("Council Criticals still open:")
        for c in open_criticals:
            items += [_critical_line(c), *_critical_recommendation(critical_lines.get(c["id"]))]
    unanswered = [q for q in questions if q["answer"] is None]
    if unanswered:
        items.append("Parked questions still unanswered:")
        for q in unanswered:
            items += _question_lines(q)
    choices = _choices(bool(open_criticals), pending, bool(questions), bool(calls), revision_pass)
    sections: list = []
    if notice:
        sections.append(stop_page.NoteSection(HEAD_NOTICE, " ".join(plain(n) for n in notice)))
    adapt = _adapt_line(list(unadapted), adapt_check_failed)
    if adapt:
        sections.append(stop_page.NoteSection("Spec changes", adapt))
    if tasks:
        sections.append(stop_page.TasksSection(HEAD_TASKS, tuple(
            stop_page.PlannedTask(plain(t["title"]), plain(t["delivers"])) for t in tasks)))
    if survey_ran_no_search:
        sections.append(stop_page.NoteSection(HEAD_SURVEY, NO_SEARCH_LINE))
    if calls:
        sections.append(stop_page.CallsSection(HEAD_CALLS, tuple(
            stop_page.WorkerCall(f"{c['id']}. {plain(c['question'])} - the worker chose: {plain(c['choice'])}",
                                 plain(c["reasoning"])) for c in calls)))
    sections += _critical_sections(criticals, critical_lines)
    if downgrades:
        sections.append(stop_page.CriticalSection(HEAD_DOWNGRADES, tuple(stop_page.Critical(
            f"{plain(d['title'])} (raised by: {', '.join(plain(r) for r in d['raised_by'])}) - lowered from "
            f"Critical: {plain(d['downgrade_reason'])}", "lowered by the council") for d in downgrades)))
    sections += _question_section(questions)
    if narrowing:
        sections.append(stop_page.NoteSection(HEAD_NARROWING, plain(narrowing)))
    if given_back:
        sections.append(stop_page.NoteSection(HEAD_GIVEN_BACK, " ".join(
            f"{plain(g['entry'])}: {plain(g['reason'])}" for g in given_back)))
    return stop_page.PageModel(f"Plan stop: {plain(title)}", stop_page.Decision(tuple(items), tuple(choices)),
                               tuple(sections))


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


def _denied(run: steps.Run, seq: int) -> str:
    """`, and a read was denied` (or the tool's call) when the engine stored a worker guard denial for the recommend
    step entered at `seq`, else nothing."""
    found = worker_guard.stored_failure_denial(run.root, seq)
    if found is None:
        return ""
    return f", and {'a read' if found[1] == 'Read' else f'a {found[1]} call'} was denied"


def _stored_recommendation(run: steps.Run) -> tuple[object, str | None]:
    """(the recommendation the latest recommend step entry stored, None) or (None, why there is none). Only the
    latest entry counts, and only when it came after the operator's latest answer; an earlier entry is never read."""
    events = run.state.events
    entered = [e["seq"] for e in events if steps._kind(e) == "step-entered" and e["step"] == RECOMMEND_STEP]
    answered = [e["seq"] for e in events if steps._kind(e) == "operator-answer"]
    if not entered:
        return None, "the recommender did not run for this stop"
    seq = max(entered)
    if answered and seq < max(answered):
        return None, "no recommendation was made since your last reply, and an earlier one is not used"
    reports = [e for e in events if steps._kind(e) == "report-outcome" and e["seq"] == seq and e["branch"] == "worker"]
    if not reports:
        return None, "the recommend worker did not finish" + _denied(run, seq)
    last = max(reports, key=lambda e: e["attempt"])
    path = (run.root / run_dir.STEPS_DIR / f"{seq:04d}-{RECOMMEND_STEP}" / "worker" / f"attempt-{last['attempt']}"
            / RECOMMENDATION_FILE)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_RECOMMENDATION_BYTES:
            raise OSError
        return json.loads(path.read_bytes()), None
    except (OSError, ValueError, RecursionError):
        return None, "the recommendation file could not be read as JSON"


def _approve_blockers(runner, spec: str) -> dict:
    """What the approve step itself would refuse for, read from the parent record now."""
    read = plan_write._read_parent(runner, spec)
    return plan_approve.blockers(read.body, gather._labels(read.sidecar))


def _recommendation(run: steps.Run, runner, view: dict) -> dict:
    stored, why = _stored_recommendation(run)
    if why is not None:
        return dict(move=None, unavailable=why, critical_lines={})
    offered = _offers_council(view["pending"], _revision_pass(run))
    judged = plan_recommend.judge(stored, view, _approve_blockers(runner, run.spec), council_offered=offered)
    if judged.move is None:
        code, reason = judged.not_shown[0]
        return dict(move=None, unavailable=f"{plain(reason)[:MAX_REASON_CHARS]} ({code})", critical_lines={})
    lines = {plan_reply.parse(line).criticals[0].id: line for line in reversed(judged.criticals)}
    return dict(move=judged.move, unavailable="", critical_lines=lines)


def read_view(run: steps.Run, runner) -> dict:
    view = plan_view.read_plan(runner, run.spec)
    unadapted, check_failed = _unadapted(run)
    return dict(view, notice=_notice(run), revision_pass=_revision_pass(run),
                survey_ran_no_search=_survey_ran_no_search(run), unadapted=unadapted, adapt_check_failed=check_failed,
                **_recommendation(run, runner, view))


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
    ap.add_argument("--full", action="store_true")
    return ap.parse_args(argv)


def _full_command(a) -> list[str]:
    """The command that prints this stop's full message in the terminal: this script with the arguments it ran
    with, and --full."""
    return [sys.executable, str(Path(__file__).resolve()), "--repo", a.repo, "--run", a.run, "--step", a.step,
            "--spec", a.spec, *(["--vault", a.vault] if a.vault else []), "--full"]


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None, publisher=None,
         publish_runner=subprocess.run, temp_root=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = steps.open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner, hostname=hostname)
        if run.spec != a.spec.removeprefix("task/"):
            raise RenderError("the run was opened for a different parent")
        view = read_view(run, runner)
        text = render_stop(**view)
        if not a.full:
            text = stop_page.deliver(page_model(**view), text, run, _full_command(a), runner=publish_runner,
                                     publisher=publisher, temp_root=temp_root, env=env)
    except Exception as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: render-failed", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
