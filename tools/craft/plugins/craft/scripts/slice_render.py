#!/usr/bin/env python3
"""Slice render: the message the operator reads at each stop of the slice step file. It writes nothing.

    slice_render.py --repo R --run RUNID --step stop|stop-decision|stop-result|stop-changed|stop-blocked|
                    stop-pr-open|stop-pr-closed --spec S [--vault V] [--full]

The run engine runs it as the `render` script of an ask step (the argv above, the vault being the vault root the
run's events live in) and shows its whole stdout as the ask's message. The step name says which stop it is:

    stop           a proposal. Sections, in this order: `You will be able to` (the claim), `Try it`, `What is
                   left of the spec`, `Criteria this slice covers` (each criterion in the spec's own words with
                   its number, grouped under the spec's own `###` headings, partly covered ones marked), `Why this
                   slice over the other surfaces`; then the visual-surface call, every write `slice_create.py
                   plan` says confirming would make, and the choices: confirm, redirect in your own words, stop.
                   The words of a criterion are read from the spec by its number; the words a proposal quotes are
                   never shown. When the plan says the proposal is stale, the writes section gives the reason
                   instead and confirm is not offered; when it says refused, the message is the fixed line
                   `proposal refused: <reason-code>` and none of the proposal's words.
                   A confirmable (or stale) proposal is also published as a page on the run's workspace
                   (`stop_page.deliver`): the page holds every criterion of the spec under its own heading with a
                   badge (covered by this slice, covered partly, left for later, waiting on a check, set aside,
                   already done), the statement and the writes; the message printed is then only the claim, the
                   choices and the page link, with a line naming the command that prints the full message. When no
                   page can be published the message is a notice followed by the full message. `--full` prints the
                   full message and publishes nothing. A refused proposal and every other stop print their
                   message as it is, with no page.
    stop-decision  a needs-decision report: its question, numbered options and recommendation (a question that
                   begins `SPEC-CHANGING:` says choosing changes the spec), with replies `choose` (the option's
                   words), `free` (the operator's own words) and `stop`.
    stop-result    a no-proposal end (the proposer's, or the prepare step's complete, waiting or stopped) as that
                   result, what confirming records, and the choices confirm or stop.
    stop-changed   a create that came back stale or refused: what changed or why, and the choices redirect (a
                   fresh proposal from the operator's words) or stop.
    stop-blocked   a prepare or finish that cannot go on (an open slice, a refusal): the reason, and stop as the
                   only choice. A prepare refused by the pull request check (a code of ship_state.REFUSAL_CODES) gets
                   that code's own remedy, naming the member, repo, branch or worktree the refusal carries when each
                   is of the safe shape.
    stop-pr-open   a built slice whose pull request is open: the slice, the pull request as a link (only when its
                   repo and number are of the expected shape), that no further slice starts while it is open and how
                   many other built slices also wait, and the choices confirm (check again) and stop.
    stop-pr-closed a built slice whose pull request was closed without merging: the same naming, the offer to
                   rebuild it (which drops that slice record so its criteria return to the candidates), and the
                   choices confirm (rebuild) and stop.

The proposer's files in its attempt folder are `proposal.json` (slice_create.py's proposal shape), `statement.json`
(`{"try_it": str, "why": str}`) and, for no-proposal, `no-proposal.json` (`{"result": complete|waiting|stopped,
"reason": str}`); `report.json` carries a needs-decision. A file that is missing, malformed or a symlink fails the
render (exit 2), so a stop never shows a proposal without its statement.

Pure renderers (`render_proposal`, `render_decision`, `render_result`, `render_changed`, `render_blocked`) take
what they show as arguments; `main` gathers it from the run, the spec and `slice_create.py plan`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_gather  # noqa: E402
import found_work  # noqa: E402
import markdown_section  # noqa: E402
import run_dir  # noqa: E402
import ship_state  # noqa: E402
import slice_create  # noqa: E402
import slice_steps as steps  # noqa: E402
import spec_parts as sp  # noqa: E402
import stop_page  # noqa: E402

PROG = "slice_render.py"
STOP_STEPS = ("stop", "stop-decision", "stop-result", "stop-changed", "stop-blocked", "stop-pr-open",
              "stop-pr-closed")
HEAD_BE_ABLE = "You will be able to"
HEAD_TRY = "Try it"
HEAD_LEFT = "What is left of the spec"
HEAD_CRITERIA = "Criteria this slice covers"
HEAD_WHY = "Why this slice over the other surfaces"
SECTION_ORDER = (HEAD_BE_ABLE, HEAD_TRY, HEAD_LEFT, HEAD_CRITERIA, HEAD_WHY)
SPEC_CHANGING = "SPEC-CHANGING:"
UNGROUPED = "Acceptance Criteria"
_CRITERION_LINE = re.compile(r"^- \*\*(AC[1-9][0-9]*)\.\*\*")
_FOLLOWUP_CODES = {
    "build-unfinished": "its build is not finished (a child task is not done, or an end phase before the close "
    "is not ticked)",
    "close-gap-not-a-manual-check": "a criterion it covers has no evidence and is not a manual check",
    "push-failed": "its last push failed and needs settling by hand",
    "lore-too-old": "this install is too old to close it; run trailhead update and slice again",
    "parent-blocked": "it is blocked, and a slice pass never closes a blocked slice; set it back to in progress "
    "or run execute on it",
    "not-a-slice-parent": "it is not an in-progress slice parent related to this spec, so a slice pass cannot "
    "close it",
    "no-unconfirmed-manual-check": "no criterion it covers is an unconfirmed manual check, so there is nothing "
    "to move to pending checks",
    "unread": "its state could not be read",
}


class RenderError(Exception):
    pass


_HEADING_LINE = re.compile(r"^( {0,3})(#|=+\s*$|-+\s*$|`{3,}|~{3,})")


def plain(text, *, lines: bool = False) -> str:
    """Worker text made safe to print: control characters (ESC and every other C0 or C1 one but newline) and
    format characters (bidi overrides, zero-width ones) are dropped, a line that would read as a heading, a
    setext underline (`=` or `-` alone or repeated) or a code fence in markdown is escaped with a backslash, and
    with `lines` false the text is one line (its newlines become spaces)."""
    text = str(text).replace("\u2028", "\n").replace("\u2029", "\n")
    text = "".join(ch for ch in text if ch == "\n" or unicodedata.category(ch) not in ("Cc", "Cf"))
    if not lines:
        text = " ".join(text.split())
    return "\n".join(_HEADING_LINE.sub(lambda m: f"{m.group(1)}\\{m.group(2)}", ln) for ln in text.split("\n"))


class SpecView:
    """The spec's criteria by number and the headings they sit under, read from its body."""

    def __init__(self, body: str):
        try:
            self.words = {c: checklist_gather._clean(w) for c, w in checklist_gather._criteria(body).items()}
        except Exception:
            raise RenderError("the spec's criteria could not be read") from None
        self.groups: list[tuple[str, list[str]]] = []
        lines, masked = markdown_section.split_body(body)
        inside, heading = False, UNGROUPED
        for line, hidden in zip(lines, masked):
            if hidden:
                continue
            if line.startswith("## "):
                inside = line[3:].strip().lower() == "acceptance criteria"
                heading = UNGROUPED
            elif inside and line.startswith("### "):
                heading = line[4:].strip() or UNGROUPED
            elif inside:
                m = _CRITERION_LINE.match(line)
                if m and m.group(1) in self.words:
                    if not self.groups or self.groups[-1][0] != heading:
                        self.groups.append((heading, []))
                    self.groups[-1][1].append(m.group(1))

    def say(self, criterion: str) -> str:
        if criterion not in self.words:
            raise RenderError(f"the spec holds no criterion {criterion}")
        return self.words[criterion]


def _bullets(spec: SpecView, ids: list[str], suffix: dict[str, str] | None = None) -> list[str]:
    return [f"- {c}{(suffix or {}).get(c, '')}: {spec.say(c)}" for c in ids]


def _left(spec: SpecView, proposal: dict, tokens: dict | None) -> list[str]:
    if tokens is None:
        return ["This spec has no numbered criteria, so there is nothing to count; the slice is stated in prose."]
    aside = [s["criterion"] for s in proposal["set_asides"]]
    left = [c for c in [*tokens["candidates"], *tokens["partial"]]
            if c not in proposal["covers"] and c not in aside]
    left = list(dict.fromkeys(left))
    lines = []
    for heading, ids in spec.groups:
        n = sum(1 for c in ids if c in left)
        lines.append(f"- {heading}: {n} of {len(ids)} left")
    if not lines:
        lines.append(f"- {len(left)} criteria left")
    still_partial = [c for c in dict.fromkeys([*tokens["partial"], *proposal["partial_covers"]])
                     if c not in proposal["covers"]]
    if still_partial:
        lines += ["", "Partly covered, still open after this slice:", *_bullets(spec, still_partial)]
    if tokens["waiting"]:
        lines += ["", "Waiting on a check, not counted above:", *_bullets(spec, tokens["waiting"])]
    if aside:
        lines += ["", "Set aside by this slice (it waits on something from outside), not counted above:",
                  *(f"- {s['criterion']}: {spec.say(s['criterion'])} (waits on: {plain(s['waits_on'])})"
                    for s in proposal["set_asides"])]
    return lines


def _criteria(spec: SpecView, proposal: dict) -> list[str]:
    chosen = [*proposal["covers"], *proposal["partial_covers"]]
    if not chosen:
        lines = ["This slice makes no criterion green and none partly green."]
        if proposal["folds"]:
            lines.append(f"It carries the follow-up entries {', '.join(proposal['folds'])}.")
        return lines
    partly = {c: " (partly)" for c in proposal["partial_covers"]}
    placed: set[str] = set()
    lines: list[str] = []
    for heading, ids in spec.groups:
        mine = [c for c in ids if c in chosen]
        if mine:
            lines += [f"### {heading}", "", *_bullets(spec, mine, partly), ""]
            placed.update(mine)
    stray = [c for c in chosen if c not in placed]
    if stray:
        lines += [f"### {UNGROUPED}", "", *_bullets(spec, stray, partly), ""]
    return lines[:-1] if lines and lines[-1] == "" else lines


CHOICES_PROPOSAL = (
    "- confirm: write the slice as listed above (answer kind `confirm`)",
    "- redirect: tell me what to change, in your own words, and I will propose again (answer kind `redirect`)",
    "- stop: end the run here and write nothing (answer kind `stop`)",
)
CHOICES_NO_CONFIRM = (
    "- redirect: tell me what to change, in your own words, and I will propose again (answer kind `redirect`)",
    "- stop: end the run here and write nothing (answer kind `stop`)",
)


def render_proposal(proposal: dict, statement: dict, spec: SpecView, tokens: dict | None, writes: list[str],
                    blocked: list[str] | None = None) -> str:
    """The stop message for a proposal. `blocked` holds the plan's reason lines when confirming cannot go on."""
    out = [f"# Slice proposal: {plain(proposal['title'])}", "", f"## {HEAD_BE_ABLE}", "", plain(proposal["claim"]), "",
           f"## {HEAD_TRY}", "", plain(statement["try_it"], lines=True), "", f"## {HEAD_LEFT}", "",
           *_left(spec, proposal, tokens), "", f"## {HEAD_CRITERIA}", "", *_criteria(spec, proposal), "",
           f"## {HEAD_WHY}", "", plain(statement["why"], lines=True), ""]
    states = proposal["enumerated_states"]
    out += ["## Visual surface", "", plain(states, lines=True) if states else "This slice touches no visual surface.",
            ""]
    if blocked:
        out += ["## The proposal cannot be applied as it stands", "", *blocked, ""]
    else:
        out += ["## Writes confirming will make", "", *([plain(w) for w in writes] or ["(none)"]), ""]
    out += ["## Your choices", "", *(CHOICES_NO_CONFIRM if blocked else CHOICES_PROPOSAL)]
    return "\n".join(out) + "\n"


_CODE = re.compile(r"[A-Za-z0-9-]{1,60}")
HELD_ANSWER_HINT = (
    "A move in this proposal carries words you never gave in this run. Redirect and say what you decided about "
    "the held entry, and a fresh proposal will carry your answer."
)


def render_refused(codes: list[str], details: list[str] | None = None) -> str:
    """The stop message for a proposal the plan refused: a fixed line, and the plan's `detail` lines, which only a
    refusal whose words are all the code's own carries; never the proposal's own words."""
    code = ", ".join(c for c in codes if _CODE.fullmatch(c)) or "unknown"
    said = [plain(d) for d in details or []]
    code = "\n\n".join([code, *said]) if said else code
    hint = [HELD_ANSWER_HINT, ""] if "operator-answer-not-recorded" in codes else []
    return "\n".join(["# The proposal cannot be applied", "", f"proposal refused: {code}", "",
                      "Nothing was written. A fresh proposal reads the spec as it is now.", "", *hint,
                      "## Your choices", "", *CHOICES_NO_CONFIRM]) + "\n"


SUMMARY_SHOWN_LINES = 3
SUMMARY_SHOWN_WIDTH = 200


def clip_summary(summary: str) -> str:
    """The first SUMMARY_SHOWN_LINES lines of a report summary, each cut to SUMMARY_SHOWN_WIDTH characters."""
    return "\n".join(ln[:SUMMARY_SHOWN_WIDTH] for ln in summary.splitlines()[:SUMMARY_SHOWN_LINES])


def render_decision(decision: dict, summary: str) -> str:
    question = plain(decision["question"])
    spec_changing = question.startswith(SPEC_CHANGING)
    out = ["# A decision is needed before a slice can be proposed", "",
           plain(clip_summary(summary), lines=True).strip(), "",
           question.removeprefix(SPEC_CHANGING).strip(), ""]
    if spec_changing:
        out += ["Choosing here changes the spec itself. It is made as an amend of the spec with your reason, not "
                "by this run.", ""]
    out += ["## Options", ""]
    out += [f"{n}. {plain(option)}" for n, option in enumerate(decision["options"], 1)]
    n = decision["options"].index(decision["recommendation"]) + 1
    out += ["", f"Recommended: {n}. {plain(decision['recommendation'])}", "", "## Your choices", "",
            "- choose: reply with the option you pick, in the option's own words (answer kind `choose`)",
            "- free: reply in your own words (answer kind `free`)",
            "- stop: end the run here and write nothing (answer kind `stop`)"]
    return "\n".join(out) + "\n"


_RESULT_WRITES = {
    "complete": "Confirming sets the spec's label craft/slice-loop=complete.",
    "waiting": "Confirming writes nothing: the loop is waiting, not stopped.",
    "stopped": "Confirming sets the spec's label craft/slice-loop=stopped and adds a note under Slice Notes.",
}
_RESULT_HEAD = {"complete": "the spec is complete", "waiting": "nothing can be built yet, criteria are waiting",
                "stopped": "the loop stops here"}


def render_result(result: str, reason: str, detail: list[str]) -> str:
    out = [f"# Nothing to slice: {_RESULT_HEAD[result]}", "", plain(reason, lines=True).strip(), "", *detail]
    if detail:
        out.append("")
    out += ["## What confirming does", "", _RESULT_WRITES[result], "", "## Your choices", "",
            "- confirm: record this result (answer kind `confirm`)",
            "- stop: end the run here and write nothing (answer kind `stop`)"]
    return "\n".join(out) + "\n"


def render_changed(outcome: str, fields: dict[str, list[str]]) -> str:
    out = ["# The slice was not written", ""]
    if outcome == "stale":
        out += ["The spec or its open slices changed since the proposal was made:", "",
                *(f"- {c}" for c in fields.get("changed", []))]
    else:
        out += [f"The proposal was refused ({', '.join(fields.get('reason-code', ['no reason given']))}).", ""]
    out += ["", f"Remedy: {', '.join(fields.get('remedy', ['propose again from the spec as it is now']))}.", "",
            "Nothing was written. A fresh proposal reads the spec as it is now.", "", "## Your choices", "",
            *CHOICES_NO_CONFIRM]
    return "\n".join(out) + "\n"


def render_blocked(lines: list[str]) -> str:
    return "\n".join(["# The slice step cannot go on", "", *lines, "", "## Your choices", "",
                      "- stop: end the run here and write nothing (answer kind `stop`)"]) + "\n"


def _open_slice_lines(fields: dict[str, list[str]]) -> list[str]:
    out = ["A slice is already open on this spec. Resume it with plan or execute, or drop it, then slice again:", ""]
    for raw in fields.get("open-slice", []):
        task, _, rest = raw.partition(" | ")
        title, _, code = rest.rpartition(" | ")
        why = _FOLLOWUP_CODES.get(code, "it has not reached done, dropped or superseded")
        out.append(f"- {plain(task)}: {plain(title or rest)} ({why})")
    return out


_REPO = re.compile(rf"{ship_state._OWNER}/{ship_state._REPO}")
_NUMBER = re.compile(r"[1-9][0-9]{0,8}")
_COUNT = re.compile(r"[0-9]{1,6}")
_MEMBER_STATE_CODES = ("branch-not-checked-out", "branch-in-sibling-worktree", "stale-worktree", "detached-head",
                       "dirty-tree")
_FORGE_CODES = ("pr-unreadable", "forge-budget-spent")


def _one(fields: dict[str, list[str]], key: str, shape: re.Pattern) -> str | None:
    """The first value of `key` when it has the safe shape, else None: a value of another shape is never shown."""
    values = fields.get(key) or []
    return values[0] if values and shape.fullmatch(values[0]) else None


def _repo_of(fields: dict[str, list[str]]) -> str | None:
    repo = _one(fields, "repo", _REPO)
    return None if repo is None or {".", ".."} & set(repo.split("/")) else repo


def _pull_url(fields: dict[str, list[str]]) -> str | None:
    repo, number = _repo_of(fields), _one(fields, "number", _NUMBER)
    return f"https://github.com/{repo}/pull/{number}" if repo and number else None


def _built_slice_lines(fields: dict[str, list[str]], what: str) -> list[str]:
    parent = _one(fields, "parent", steps.PARENT_RE)
    branch = _one(fields, "branch", ship_state.LABEL_RE)
    url = _pull_url(fields)
    name = parent or "a built slice"
    named = f"{name} (branch {branch})" if branch else name
    link = url or "its pull request could not be read (the repo or number it was stored with is not usable)"
    return [f"{named} {what}", "", f"Pull request: {link}"]


def _others_line(fields: dict[str, list[str]], waits: str) -> list[str]:
    count = _one(fields, "others", _COUNT)
    if not count or not int(count):
        return []
    n = int(count)
    return ["", f"{n} other built slice{'s' if n != 1 else ''} also {waits}."]


def render_pr_open(fields: dict[str, list[str]]) -> str:
    out = ["# A built slice is waiting to be merged", "",
           *_built_slice_lines(fields, "has an open pull request."), "",
           "No further slice is started while that pull request is open. Merge it, then answer confirm and the "
           "pull request is checked again; answer stop to end the run here.",
           *_others_line(fields, "wait on their pull requests"), "", "## Your choices", "",
           "- confirm: check the pull request again (answer kind `confirm`)",
           "- stop: end the run here and write nothing (answer kind `stop`)"]
    return "\n".join(out) + "\n"


def render_pr_closed(fields: dict[str, list[str]]) -> str:
    out = ["# A built slice's pull request was closed without merging", "",
           *_built_slice_lines(fields, "has a pull request that was closed without being merged."), "",
           "Rebuilding the slice drops that slice record, so its criteria return to the candidates. Answer confirm "
           "to rebuild it, or stop to end the run here.",
           *_others_line(fields, "have a pull request in this state"), "", "## Your choices", "",
           "- confirm: rebuild the slice (answer kind `confirm`)",
           "- stop: end the run here and write nothing (answer kind `stop`)"]
    return "\n".join(out) + "\n"


def _ship_remedy(code: str, fields: dict[str, list[str]]) -> str:
    member = _one(fields, "member", ship_state.MEMBER_NAME_RE)
    in_member = f"member {member}" if member else "the member that holds it"
    worktree = _one(fields, "worktree", ship_state.WORKTREE_PATH_RE)
    if code == "branch-in-sibling-worktree":
        where = f"the worktree at {worktree}" if worktree else "the worktree outside this workspace that holds it"
        return f"finish or ship from {where}, which has the branch; do not use this workspace for it"
    remedies = {
        "pr-unreadable": "run the step again; if it persists, check that gh is authenticated and the forge is "
                         "reachable",
        "invalid-branch-label": "correct the slice parent's craft/branch label to a plain branch name",
        "branch-not-found": "push or create the branch, or correct the slice parent's craft/branch label; if the "
                           "branch lives outside this workspace, remove the label so this run stops looking for it, "
                           "which also ends the pull request check for this slice",
        "no-forge-member": "give a member a github.com origin or work from a workspace that has one",
        "forge-budget-spent": "run the step again",
        "branch-not-checked-out": f"check the branch out in {in_member}, then run the step again",
        "stale-worktree": f"run git worktree prune in {in_member}, then run the step again",
        "detached-head": f"switch {in_member} to the branch, then run the step again",
        "dirty-tree": f"commit or discard the tracked changes in {in_member}, then run the step again",
    }
    if code not in remedies:
        raise RenderError(f"no remedy is written for the refusal code {code}")
    return remedies[code]


def _ship_refusal_lines(code: str, fields: dict[str, list[str]]) -> list[str]:
    branch = _one(fields, "branch", ship_state.LABEL_RE)
    member = _one(fields, "member", ship_state.MEMBER_NAME_RE)
    repo = _repo_of(fields)
    if code in _MEMBER_STATE_CODES:
        subject = [f"member {member}" if member else None, f"branch {branch}" if branch else None]
    elif code in _FORGE_CODES:
        subject = [f"repo {repo}" if repo else None, f"branch {branch}" if branch else None]
    else:
        subject = []
    subject = [s for s in subject if s]
    return [f"The pull request check was refused ({code}).",
            *([f"It concerns {', '.join(subject)}."] if subject else []),
            f"Remedy: {_ship_remedy(code, fields)}."]


_GENERIC_REMEDY = ("nothing was changed; slice again to see where the slice stands, and if the same reason comes back "
                   "check that the vault and the slice parent's record are readable")
_REFUSAL_REMEDIES = {
    "not-pr-closed": "nothing was dropped because the last check did not end on a closed pull request; slice again "
                     "to see where it stands",
    "not-a-done-slice-parent": "nothing was dropped because the parent is no longer a done slice parent of this "
                               "spec; slice again to see where it stands",
}


def _refused_lines(fields: dict[str, list[str]]) -> list[str]:
    shown = (fields.get("reason-code") or [""])[0]
    if shown in ship_state.REFUSAL_CODES:
        return _ship_refusal_lines(shown, fields)
    code = ", ".join(fields.get("reason-code", ["no reason given"]))
    remedy = ", ".join(fields.get("remedy", [])) or _REFUSAL_REMEDIES.get(code, _GENERIC_REMEDY)
    return [f"The step was refused ({code}).", f"Remedy: {remedy}."]


def _no_candidate_detail(spec: SpecView, fields: dict[str, list[str]]) -> tuple[str, list[str]]:
    waiting = [c.strip() for c in ", ".join(fields.get("waiting", [])).split(",") if c.strip()]
    if waiting:
        return (f"{len(waiting)} criteria are waiting on a manual check or set aside, so nothing is buildable yet.",
                ["Waiting criteria:", *_bullets(spec, waiting)])
    if "ended" in fields:
        return ("Every acceptance criterion is covered and the ledger certifies it "
                f"({fields['ended'][0]}).", [])
    code = ", ".join(fields.get("reason-code", ["no reason given"]))
    folded = ", ".join(fields.get("entries-folded", []))
    return (f"The spec cannot be certified complete and no candidate is left ({code}).",
            [f"Entries folded into a slice that has not settled them: {folded}."] if folded else [])


# -- gathering ----------------------------------------------------------------


def _json(path: Path, what: str):
    try:
        return json.loads(run_dir.read_regular_text(path))
    except (OSError, ValueError):
        raise RenderError(f"{what} is missing or is not JSON") from None


def _need(doc, keys: tuple[str, ...], what: str):
    if not isinstance(doc, dict) or any(not isinstance(doc.get(k), str) or not doc[k].strip() for k in keys):
        raise RenderError(f"{what} needs {', '.join(keys)}")
    return doc


def _plan(run: steps.Run, proposal: Path, runner) -> tuple[str, dict[str, list[str]]]:
    argv = ["plan", f"--spec={run.spec}", "--proposal", str(proposal), "--dir", str(run.root), "--run", run.runid,
            *steps.answer_argv(run)]
    code, out, _ = steps._call(slice_create.main, argv, runner=runner)
    if code != 0 or not out.startswith("outcome: "):
        raise RenderError("slice_create.py plan could not run")
    first, _, _ = out.partition("\n")
    return first.removeprefix("outcome: "), steps._fields(out)


def with_notes(text: str, notes: list[str]) -> str:
    """`text` with the prepare step's notes in a section ahead of the choices."""
    if not notes:
        return text
    section = "\n".join(["## Notes", "", *(f"- {n}" for n in notes), "", "## Your choices"])
    return text.replace("## Your choices", section, 1)


def render_stop(step: str, run: steps.Run, spec: SpecView, runner) -> str:
    return _stop(step, run, spec, runner)[0]


def _stop(step: str, run: steps.Run, spec: SpecView, runner) -> tuple[str, stop_page.PageModel | None]:
    """The full message of a stop and, for a proposal the plan did not refuse, the page that carries it."""
    notes = steps.read_result(run, "prepare")["fields"].get("note", [])
    if step == "stop":
        text, page = _proposal_stop(run, spec, runner, notes)
        return with_notes(text, notes), page
    return with_notes(_stop_message(step, run, spec, runner), notes), None


def _proposal_stop(run: steps.Run, spec: SpecView, runner, notes) -> tuple[str, stop_page.PageModel | None]:
    """The full message of a proposal stop (before the prepare notes go in) and its page, None when refused."""
    attempt = steps.latest_attempt(run, "propose")
    if attempt is None:
        raise RenderError("the log shows no accepted propose attempt")
    folder = attempt[0]
    proposal = _json(folder / steps.PROPOSAL_FILE, "proposal.json")
    statement = _need(_json(folder / "statement.json", "statement.json"), ("try_it", "why"), "statement.json")
    try:
        tokens = _json(run.root / "slice-inputs.json", "slice-inputs.json")["tokens"]
    except (RenderError, KeyError):
        tokens = None
    try:
        outcome, fields = _plan(run, folder / steps.PROPOSAL_FILE, runner)
        writes = [f"- {w}" for w in fields.get("write", [])]
        blocked = None
        if outcome == "refused":
            return render_refused(fields.get("reason-code", []), fields.get("detail", [])), None
        if outcome != "plan":
            blocked = [f"- {c}" for c in fields.get("changed", [])]
        text = render_proposal(proposal, statement, spec, tokens, writes, blocked)
    except (KeyError, TypeError) as exc:
        raise RenderError(f"proposal.json is not a proposal ({exc})") from None
    return text, page_model(proposal, statement, spec, tokens, writes, blocked, notes)


def _stop_message(step: str, run: steps.Run, spec: SpecView, runner) -> str:
    if step == "stop-decision":
        attempt = steps.latest_attempt(run, "propose")
        if attempt is None:
            raise RenderError("the log shows no accepted propose attempt")
        report = _json(attempt[0] / run_dir.REPORT_FILE, "report.json")
        decision = report.get("decision")
        if not isinstance(decision, dict):
            raise RenderError("the report holds no decision")
        return render_decision(decision, str(report.get("summary", "")))
    if step == "stop-result":
        came = steps.last_entered(run, ("prepare", "recheck", "propose"))
        if came == "propose":
            result, reason = steps.finish_source(run)
            return render_result(result, reason, [])
        prepared = steps.read_result(run, came or "prepare")
        reason, detail = _no_candidate_detail(spec, prepared["fields"])
        return render_result(prepared["outcome"], reason, detail)
    if step in ("stop-pr-open", "stop-pr-closed"):
        fields = steps.read_result(run, "prepare")["fields"]
        return (render_pr_open if step == "stop-pr-open" else render_pr_closed)(fields)
    if step == "stop-changed":
        created = steps.read_result(run, "create")
        return render_changed(created["outcome"], created["fields"])
    came = steps.last_entered(run, ("prepare", "recheck", "finish"))
    done = steps.read_result(run, came or "prepare")
    if done["outcome"] == "open-slice":
        return render_blocked(_open_slice_lines(done["fields"]))
    return render_blocked(_refused_lines(done["fields"]))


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


_PAGE_STATUS_ORDER = ("covered", "partly-covered", "set-aside", "waiting-on-a-check", "left-for-later")


def _status_of(criterion: str, proposal: dict, tokens: dict | None) -> str | None:
    """The status a criterion has on the page: what the proposal does with it, else where the tokens place it.
    With no tokens a criterion the proposal does not choose has no status."""
    if criterion in proposal["covers"]:
        return "covered"
    if criterion in proposal["partial_covers"]:
        return "partly-covered"
    if criterion in [s["criterion"] for s in proposal["set_asides"]]:
        return "set-aside"
    if tokens is None:
        return None
    if criterion in tokens["waiting"]:
        return "waiting-on-a-check"
    if criterion in [*tokens["candidates"], *tokens["partial"]]:
        return "left-for-later"
    return "already-done"


def _criteria_sections(spec: SpecView, proposal: dict, tokens: dict | None) -> list:
    waits = {s["criterion"]: s["waits_on"] for s in proposal["set_asides"]}
    chosen = [*proposal["covers"], *proposal["partial_covers"], *waits]
    for c in chosen:
        spec.say(c)
    groups = [(heading, list(ids)) for heading, ids in spec.groups]
    placed = {c for _, ids in groups for c in ids}
    stray = [c for c in dict.fromkeys(chosen) if c not in placed]
    if stray:
        groups.append((UNGROUPED, stray))
    sections = []
    for heading, ids in groups:
        shown = []
        for c in ids:
            status = _status_of(c, proposal, tokens)
            if status is None:
                continue
            aside = f" (waits on: {plain(waits[c])})" if c in waits else ""
            shown.append(stop_page.Criterion(f"{c}: {spec.say(c)}{aside}", status))
        if shown:
            sections.append(stop_page.CriteriaSection(plain(heading), tuple(shown)))
    return sections


def _write_task(write: str) -> stop_page.PlannedTask:
    name, _, detail = plain(write).removeprefix("- ").partition(" | ")
    return stop_page.PlannedTask(name, detail)


def page_model(proposal: dict, statement: dict, spec: SpecView, tokens: dict | None, writes: list[str],
               blocked: list[str] | None = None, notes=()) -> stop_page.PageModel:
    """The proposal stop as a page: the decision (the claim, the plan's reason when confirming cannot go on, the
    prepare notes, the choices), then the spec's every criterion under its own headings with its status, the
    statement, the visual surface and the writes confirming would make. A criterion's words come from the spec."""
    items = [f"{HEAD_BE_ABLE}: {plain(proposal['claim'])}"]
    if blocked:
        items += [plain(b).removeprefix("- ") for b in ["The proposal cannot be applied as it stands:", *blocked]]
    items += [f"Note: {plain(n)}" for n in notes]
    choices = CHOICES_NO_CONFIRM if blocked else CHOICES_PROPOSAL
    sections: list = [stop_page.NoteSection(HEAD_TRY, plain(statement["try_it"], lines=True)),
                      stop_page.NoteSection(HEAD_WHY, plain(statement["why"], lines=True))]
    criteria = _criteria_sections(spec, proposal, tokens)
    sections += criteria or [stop_page.NoteSection(HEAD_CRITERIA, " ".join(_criteria(spec, proposal)))]
    states = proposal["enumerated_states"]
    sections.append(stop_page.NoteSection(
        "Visual surface", plain(states, lines=True) if states else "This slice touches no visual surface."))
    if not blocked:
        sections.append(stop_page.TasksSection("Writes confirming will make", tuple(_write_task(w) for w in writes)))
    return stop_page.PageModel(f"Slice proposal: {plain(proposal['title'])}",
                               stop_page.Decision(tuple(items), tuple(c.removeprefix("- ") for c in choices)),
                               tuple(sections), stage="slice")


def full_command(script, a) -> list[str]:
    """The command that prints a stop's full message in the terminal: `script` (a render script taking this
    module's arguments) with the arguments it ran with, and --full."""
    return [sys.executable, str(Path(script).resolve()), "--repo", a.repo, "--run", a.run, "--step", a.step,
            "--spec", a.spec, *(["--vault", a.vault] if a.vault else []), "--full"]


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None, publisher=None,
         publish_runner=subprocess.run, temp_root=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = steps.open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner, hostname=hostname)
        if run.spec != a.spec.removeprefix("spec/"):
            raise RenderError("the run was opened for a different spec")
        try:
            spec = SpecView(sp.read_spec(runner, run.spec).body)
        except Exception as exc:
            if isinstance(exc, RenderError):
                raise
            raise RenderError("the spec could not be read") from None
        text, page = _stop(a.step, run, spec, runner)
        if page is not None and not a.full:
            text = stop_page.deliver(page, text, run, full_command(__file__, a), runner=publish_runner,
                                     publisher=publisher, temp_root=temp_root, env=env)
    except (RenderError, steps.StepFailed) as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: render-failed", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
