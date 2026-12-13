#!/usr/bin/env python3
"""Gauntlet render: the message and page of the gauntlet's direction stop.

    gauntlet_render.py --repo R --run RUNID --step direction --spec S [--vault V] [--full]

The run engine runs it as the `render` script of the direction ask (the argv above, the vault being the vault root
the run's events live in) and shows its whole stdout as the ask's message. `S` is the spec's name (bare or
`spec/<name>`) and must be the one the run was opened for. Everything shown is read from the run directory: the
numbered design changes of the latest numbering (`design-changes.json`, which the number step wrote from the
accepted judgement), the findings behind each (`judge-inputs.json`), the reviewers that reported or failed (the
collect step's stored result) and, after a refused answer, that step's stored refusal.

The message, in spec terms and in number order. With design changes: one numbered entry each (`N. heading`), then
what it does and why, the settled decision it quotes (a change that revisits one) or its options with their costs and
the recommended one marked (a change that decides an open item), its recommendation and reason, its full reasoning
when it has one (a security finding's), that it needs the operator, and how many spec edits it carries. With none: that
the direction holds, one line per group of reviewers saying what it checked, or that its reviewer did not report. A
reviewer that did not report is named in plain words with a recommendation to re-run it or proceed without it, and the
reason. The choices follow: go (offered only while no design change is open), re-run (only while a reviewer failed),
a reply in the operator's own words, stop. No message names a finding identifier or a criterion number: a design
change whose shown text does is not rendered (the judge's file check refuses such text, so this guards a file changed
since).

The stop is also published as a page on the run's workspace (`stop_page.deliver`): the decision holds the message's
entries and choices, then one section per design change opens on its options and reasoning, then the findings behind
it, then its edits before and after. The message printed is the decision, the page link and a line naming the command
that prints the full message; when no page can be published it is a notice followed by the full message. `--full`
prints the full message and publishes nothing and records nothing.

At the `fine-stop` step the same script renders the fine stop instead, from the `fine-set.json` the sift step wrote
(gauntlet_fine.render_stop and page_model hold what it shows); it records no anchor. After the sift step sent items back
the direction stop's notice says how many.

Unless `--full`, the render records the spec's revision at the moment it rendered, in the run directory's
`direction-stop.json` ({spec, revision, seq}): the anchor a later write compares the spec to.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import found_work  # noqa: E402
import gauntlet_findings  # noqa: E402
import gauntlet_fine  # noqa: E402
import gauntlet_judge  # noqa: E402
import gauntlet_prepare  # noqa: E402
import gauntlet_writeplan  # noqa: E402
import run_dir  # noqa: E402
import slice_steps as steps  # noqa: E402
import spec_parts as sp  # noqa: E402
import stop_page  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402
from slice_render import RenderError, full_command, plain  # noqa: E402

PROG = "gauntlet_render.py"
STOP_STEPS = ("direction", "confirm", "fine-stop")
RITUAL = "gauntlet"
ANCHOR_FILE = "direction-stop.json"
ANSWER_STEPS = ("go", "rerun", "settle", "write", "sift")
HEAD_CHANGES = "Design changes"
HEAD_HOLDS = "The direction holds"
HEAD_FAILED = "A reviewer did not report"
HEAD_NOTICE = "What just happened"
HEAD_CHOICES = "Your choices"
REVIEWERS = gauntlet_findings.REVIEWERS

GROUPS = (
    ("Facts", ("facts",), "whether what the spec says about the working tree is true"),
    ("Premises", ("premise",), "whether the problem and the objectives hold up"),
    ("The four lenses", ("builder", "breaker", "attacker", "advocate"),
     "how the spec reads to a builder, a breaker, an attacker and the operator's advocate"),
    ("Consistency", ("consistency",), "whether the spec agrees with itself"),
    ("Underdetermination", ("divergence",), "whether two readers would build different things from the spec"),
)
REVIEWER_NAMES = {
    "facts": "the facts check", "premise": "the premise check", "builder": "the builder lens",
    "breaker": "the reliability lens", "attacker": "the security lens", "advocate": "the operator's-advocate lens",
    "consistency": "the consistency pass", "divergence": "the underdetermination pass",
}
RECOMMENDATIONS = {
    "facts": ("re-run", "a claim nobody checked may be false, and every other reviewer trusts the spec's facts"),
    "premise": ("re-run", "the problem and objectives are what everything rests on, and nobody challenged them"),
    "builder": ("proceed", "the other lenses still read the spec, and a gap in buildability shows at the plan stop"),
    "breaker": ("re-run", "reliability gaps are the ones that fail after release, and nobody looked for them"),
    "attacker": ("re-run", "a security hole nobody looked for ships unseen, and a security finding is never a "
                           "wording matter"),
    "advocate": ("proceed", "your own side of the spec is yours to read, and the other reviewers covered the rest"),
    "consistency": ("proceed", "a contradiction inside the spec is caught again when the criteria are checked"),
    "divergence": ("proceed", "ambiguity the others missed is a risk you can accept rather than a block"),
}
_FINDING = gauntlet_judge._FINDING_IN_TEXT
_CRITERION = gauntlet_judge._CRITERION_IN_TEXT


# -- reading the run ---------------------------------------------------------------------------------------


def current_changes(run_root) -> list[dict]:
    """The design changes of the run's latest numbering, as `design-changes.json` holds them, in number order."""
    doc = steps.read_json(Path(run_root) / gauntlet_judge.HELD_FILE, "design-changes-missing")
    try:
        by_number = {int(c["number"]): c for c in doc["design_changes"]}
        return [by_number[n] for n in sorted({int(n) for n in doc["numbers"]})]
    except (KeyError, TypeError, ValueError):
        raise steps.StepFailed("design-changes-unreadable", "design-changes.json does not hold numbered changes") \
            from None


def held_changes(run_root) -> list[dict]:
    """Every design change the run has held across its rounds, as `design-changes.json` holds them, in number order."""
    doc = steps.read_json(Path(run_root) / gauntlet_judge.HELD_FILE, "design-changes-missing")
    try:
        return sorted(({**c, "number": int(c["number"])} for c in doc["design_changes"]), key=lambda c: c["number"])
    except (KeyError, TypeError, ValueError):
        raise steps.StepFailed("design-changes-unreadable", "design-changes.json does not hold numbered changes") \
            from None


def failed_reviewers(run_root, ritual: str = RITUAL) -> list[str]:
    """The reviewers the latest collect step found had no accepted report, in review order."""
    doc = steps.read_json(Path(run_root) / run_dir.result_file("collect", ritual), "result-missing")
    try:
        failed = doc["fields"].get("failed", [])
    except (KeyError, AttributeError):
        failed = []
    return [r for r in REVIEWERS if r in failed]


def _behind(run_root: Path) -> dict[str, dict]:
    try:
        doc = steps.read_json(run_root / gauntlet_judge.JUDGE_INPUTS_FILE, "inputs-missing")
        return {f"{r['reviewer']}:{f['id']}": {"lens": REVIEWER_NAMES.get(r["reviewer"], r["reviewer"]),
                                               "severity": f.get("severity", ""), "text": f.get("text", "")}
                for r in doc["reports"] for f in r["findings"]}
    except (steps.StepFailed, KeyError, TypeError):
        return {}


def _notice(run: steps.Run) -> list[str]:
    came = steps.last_entered(run, ANSWER_STEPS)
    if came is None:
        return []
    stored = steps.read_json(run.root / run_dir.result_file(came, RITUAL), "result-missing")
    fields = stored.get("fields", {})
    affected = ""
    if came == "sift":
        returned = fields.get("returned", [])
        if stored.get("outcome") != "direction" or not returned:
            return []
        n = len(returned)
        return [f"The fine pass sent back {n} {'item that reaches' if n == 1 else 'items that reach'} the design "
                f"(design change{'' if n == 1 else 's'} {', '.join(plain(r) for r in returned)}). "
                "Settle them here; the fine pass runs again once the direction is settled."]
    if came == "write":
        word = "confirmation"
        if fields.get("changed"):
            affected = f" Affected: {', '.join(plain(c) for c in fields['changed'])}."
    elif came == "settle":
        if not fields.get("reason-code"):
            return []
        word = "answer"
    elif stored.get("outcome") != "refused":
        return []
    else:
        word = "go" if came == "go" else "re-run"
    code = (fields.get("reason-code") or ["refused"])[0]
    remedy = (fields.get("remedy") or [""])[0]
    return [f"Your {word} was not accepted ({plain(code)}). Nothing was changed. {plain(remedy)}{affected}".strip()]


def _title(run: steps.Run) -> str:
    """The spec's title as the prepare step read it, else the spec's name."""
    try:
        return steps.read_json(run.root / gauntlet_prepare.INPUTS_FILE, "inputs-missing")["title"]
    except (steps.StepFailed, KeyError):
        return run.spec


def read_view(run: steps.Run, runner) -> dict:
    behind = _behind(run.root)
    changes = [dict(c, behind=[behind[f["id"]] for f in c.get("findings", []) if f.get("id") in behind])
               for c in current_changes(run.root)]
    return dict(title=_title(run), spec=run.spec, changes=changes, failed=failed_reviewers(run.root, RITUAL),
                notice=_notice(run))


# -- the message ----------------------------------------------------------------------------------------------


def _checked(change: dict) -> None:
    n = change["number"]
    texts = {f: change.get(f) for f in ("heading", "does", "why", "quote", "recommendation", "reason", "reasoning")}
    for i, option in enumerate(change.get("options") or [], 1):
        texts[f"option {i}'s text"], texts[f"option {i}'s cost"] = option.get("text"), option.get("cost")
    for field, text in texts.items():
        if isinstance(text, str) and (_FINDING.search(text) or _CRITERION.search(text)):
            raise RenderError(f"design change {n}'s {field} names a finding identifier or a criterion number")


def _entry(change: dict) -> list[str]:
    decides = change.get("kind") == "decides"
    out = [f"{change['number']}. {plain(change['heading'])}",
           f"   Kind: {'decides something the spec leaves open' if decides else 'revisits something the spec settles'}",
           f"   What it does: {plain(change['does'])}", f"   Why: {plain(change['why'])}"]
    if change.get("quote"):
        out.append(f"   The spec settles: \"{plain(change['quote'])}\"")
    if change.get("options"):
        out.append("   Options:")
        out += [f"   - {plain(o['text'])} (cost: {plain(o['cost'])})"
                + (" - recommended" if o.get("recommended") else "")
                for o in change["options"]]
    out += [f"   Recommendation: {plain(change['recommendation'])}", f"   Reason: {plain(change['reason'])}"]
    if change.get("reasoning"):
        out.append(f"   Full reasoning: {plain(scrub_credential_shaped(change['reasoning']))}")
    out.append("   Needs you: yes - " + ("pick an option, or say your own" if decides
                                         else "keep what the spec settles, or change it"))
    edits = len(change.get("edits") or [])
    out.append(f"   Spec edits: {edits}" + (" (the page shows each before and after)" if edits else ""))
    return out


def _group_line(name: str, members: tuple, what: str, failed: list[str]) -> str:
    down = [m for m in members if m in failed]
    if not down:
        return f"- {name}: checked {what}."
    names = ", ".join(REVIEWER_NAMES[m] for m in down)
    if len(down) == len(members):
        return f"- {name}: did not report ({names})."
    return f"- {name}: did not report ({names}); the rest checked {what}."


def _failed_lines(failed: list[str]) -> list[str]:
    out = []
    for name in failed:
        plain_name = REVIEWER_NAMES[name]
        kind, reason = RECOMMENDATIONS[name]
        say = "re-run it" if kind == "re-run" else "proceed without it"
        out.append(f"- {plain_name[:1].upper()}{plain_name[1:]} did not report. Recommendation: {say}. "
                   f"Reason: {reason}.")
    return out


def _choices(changes: list[dict], failed: list[str]) -> list[str]:
    out = []
    if changes:
        out.append("- go is refused while a design change is open; settle each in your own words")
    else:
        out.append("- go: nothing is open, so move on to the fine pass (answer kind `approve`)")
    if failed:
        out.append(f"- re-run: run {REVIEWER_NAMES[failed[0]]} again"
                   + (", the others after" if len(failed) > 1 else "")
                   + " (answer kind `redirect`)")
    out.append("- your own words: answer, ask or push back, naming a design change by its number; no fixed form "
               "(answer kind `reply`)")
    out.append("- stop: end the run here and change nothing (answer kind `stop`)")
    return out


def _sections(*, title, spec, changes, failed, notice) -> list[tuple[str, list[str]]]:
    changes = sorted(changes, key=lambda c: c["number"])
    for change in changes:
        _checked(change)
    out: list[tuple[str, list[str]]] = []
    if notice:
        out.append((HEAD_NOTICE, [plain(n) for n in notice]))
    if changes:
        body: list[str] = []
        for change in changes:
            body += _entry(change)
        out.append((HEAD_CHANGES, body))
    else:
        out.append((HEAD_HOLDS, ["The review found nothing that changes the design; every wording matter goes to the "
                                 "fine pass once you say go. What each group of reviewers checked:",
                                 *(_group_line(n, m, w, failed) for n, m, w in GROUPS)]))
    if failed:
        out.append((HEAD_FAILED, _failed_lines(failed)))
    out.append((HEAD_CHOICES, _choices(changes, failed)))
    return out


def render_stop(*, title, spec, changes, failed, notice) -> str:
    out = [f"# Spec review stop: {plain(title)}", "", f"Spec: spec/{plain(spec)}", ""]
    for heading, lines in _sections(title=title, spec=spec, changes=changes, failed=failed, notice=notice):
        out += [f"## {heading}", "", *lines, ""]
    return "\n".join(out)


# -- the page ------------------------------------------------------------------------------------------------


def page_model(*, title, spec, changes, failed, notice) -> stop_page.PageModel:
    sections = _sections(title=title, spec=spec, changes=changes, failed=failed, notice=notice)
    items = [f"Spec: spec/{plain(spec)}"]
    for heading, lines in sections:
        if heading != HEAD_CHOICES:
            items += [f"{heading}:", *lines]
    choices = next(lines for heading, lines in sections if heading == HEAD_CHOICES)
    details = tuple(
        stop_page.DesignChangeSection(
            f"{c['number']}. {plain(c['heading'])}", int(c["number"]), str(c.get("kind", "")),
            plain(c.get("quote") or ""),
            tuple(stop_page.DesignOption(plain(o["text"]), plain(o["cost"]), bool(o.get("recommended")))
                  for o in c.get("options") or []),
            plain(c["recommendation"]), plain(c["reason"]),
            plain(scrub_credential_shaped(c.get("reasoning") or ""), lines=True),
            tuple(stop_page.DesignFinding(plain(b["lens"]), plain(b["severity"]), plain(b["text"]))
                  for b in c.get("behind") or []),
            tuple(stop_page.DesignEdit(plain(e["before"], lines=True), plain(e["after"], lines=True))
                  for e in c.get("edits") or []))
        for c in sorted(changes, key=lambda c: c["number"]))
    return stop_page.PageModel(f"Spec review stop: {plain(title)}", stop_page.Decision(tuple(items), tuple(choices)),
                               details, stage="spec")


# -- running -------------------------------------------------------------------------------------------------


def _record_anchor(run: steps.Run, runner) -> None:
    read = sp.read_spec(runner, run.spec, None)
    sp.write_json_atomically(str(run.root / ANCHOR_FILE),
                             {"spec": run.spec, "revision": read.revision, "seq": run.state.seq})


def _reply_notice(run: steps.Run) -> list[str]:
    """After a reply of approval lines mixed with other words went to the fine drafter: the lines were not taken."""
    fields = steps.read_json(run.root / run_dir.result_file("fine-reply", RITUAL), "result-missing").get("fields", {})
    lines = [f"approve {plain(i)}" for i in fields.get("approval-lines-not-taken", [])]
    if not lines:
        return []
    return [f"Your reply held {', '.join(lines)} among other words, so the approval was not taken and the fine pass "
            "was drafted again. Send each approval line on its own when you are ready to approve."]


def _accept_notice(run: steps.Run) -> list[str]:
    """After the accept step sent the run back to the fine stop: what was not taken and why, as the step stored it."""
    came = steps.last_entered(run, ("accept", "sift", "fine-reply", "direction"))
    if came == "sift" and steps.last_entered(run, ("fine-reply", "direction", "accept")) == "fine-reply":
        return _reply_notice(run)
    if came != "accept":
        return []
    fields = steps.read_json(run.root / run_dir.result_file("accept", RITUAL), "result-missing").get("fields", {})
    code = (fields.get("reason-code") or ["refused"])[0]
    return [f"Your acceptance was not taken ({plain(code)}).",
            *(plain(line) for line in fields.get("lines", []))]


def fine_view(run: steps.Run) -> dict:
    """What the fine stop is built from: the fine set the sift step wrote."""
    stored = steps.read_json(run.root / gauntlet_fine.SET_FILE, "fine-set-missing")
    try:
        return dict(title=stored["title"], spec=run.spec, gist=stored["gist"], edits=stored["edits"],
                    classes=stored["classes"], notice=_accept_notice(run),
                    supersedes=stored.get("supersedes"))
    except KeyError:
        raise steps.StepFailed("fine-set-unreadable", "fine-set.json does not hold the fine pass") from None


def confirm_view(run: steps.Run, runner) -> dict:
    """What the confirm stop is built from: the run's own files and the spec as it reads now."""
    anchor = steps.read_json(run.root / ANCHOR_FILE, "anchor-missing")
    read = sp.read_spec(runner, run.spec, None)
    return dict(title=_title(run), spec=run.spec, changes=current_changes(run.root),
                settlements=gauntlet_writeplan.read_settlements(run.root), body=read.body, revision=read.revision,
                recorded=anchor["revision"], notice=_notice(run))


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


def main(argv: list[str], *, runner=None, env=None, git=run_dir._git, now=None, hostname=None, publisher=None,
         publish_runner=subprocess.run, temp_root=None) -> int:
    runner = runner or found_work.lore_runner
    env = os.environ if env is None else env
    try:
        a = _parse(argv)
        run = steps.open_run(a.repo, a.run, a.vault, env=env, git=git, now=now, runner=runner, hostname=hostname)
        if run.spec != a.spec.removeprefix("spec/"):
            raise RenderError("the run was opened for a different spec")
        if a.step == "confirm":
            text = gauntlet_writeplan.build(**confirm_view(run, runner)).message
            sys.stdout.write(text)
            return 0
        fine = a.step == "fine-stop"
        view = fine_view(run) if fine else read_view(run, runner)
        text = gauntlet_fine.render_stop(**view) if fine else render_stop(**view)
        if not a.full:
            model = gauntlet_fine.page_model(**view) if fine else page_model(**view)
            if not fine:
                _record_anchor(run, runner)
            text = stop_page.deliver(model, text, run, full_command(__file__, a), runner=publish_runner,
                                     publisher=publisher, temp_root=temp_root, env=env)
    except Exception as failed:
        print(f"{PROG}: reason: {failed}", file=sys.stderr)
        print(f"{PROG}: reason-code: render-failed", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
