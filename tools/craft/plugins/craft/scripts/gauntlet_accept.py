#!/usr/bin/env python3
"""Gauntlet accept: what accepting the fine stop writes, in order, and how a run that stops partway is resumed.

    accept(run_root, spec=, vault=, words=, runner=, ledger=None, today=None) -> (outcome, fields)

`words` are the operator's own words at the fine stop. They approve a human-only check only through an exact line
(`approve ACn`, human_only.py's own reading) and only when the words hold nothing but such lines, so a plain-words
reply, a reply that mixes lines with other words, a line naming another number and a line for a
criterion reworded since it was shown approve nothing. Nothing is read from the words but those lines.

The writes, in order, each recorded in the run's write ledger (gauntlet_ledger.py) as it lands and skipped on a re-run
once it has, so a crash at any point is resumed by running the step again:

    gap-tasks    gap_task.ensure for each stopgap's means (a task whose means match is reused, so a re-run finds the one
                 it created)
    fine-edits   one revision-checked write of the fine pass edits, the script-rendered class qualifiers (a stopgap's
                 carries the gap task's link; a human-only check whose exact approval line the reply lacks, or whose
                 wording changed since it was shown, gets none and stays unclassed) and the decisions landings repointed
    set-aside    the set-aside entries (set_aside.py's writer)
    approvals    each approved human-only check, by human_only.py's approve, bound to the fingerprint the stop showed
    ready-flip   ready_flip.py: the design-level summary as the stamp, appended after any existing finding-level
                 Gauntlet section (which is kept as it is), in the write that flips the status
    retire       a `craft/supersedes` label's predecessor is retired (`lore record supersede`) and then the label is
                 cleared; a refusal leaves the label and puts the command to run again in the end report

Before the first write that changes the spec the final body is put through the ready gate in memory (gap tasks aside,
which the gate has to read). A refusal (`refused`, reason-code `ready-gate-refused`) writes nothing and
`fields["lines"]` holds the gate's lines with what would clear each; a `craft/supersedes` label that is not a spec id
(`supersedes-label-invalid`) is refused the same way and never put into a command. `stale` (an edit's before text is
gone, or the spec was changed by someone else after this step began a write) writes nothing either. Both go back to the
fine stop. A write lore rejects fails the step (`StepFailed`, exit 2) with nothing retried here. `accepted` carries
`report`, the lines the run's end message shows.

The summary lines, one bullet each: the reviewers that reported and the maturity, the design changes settled, the fine
pass, the approvals given, and one line for each design change the operator accepted as a risk or disputed, quoting
their own reason when they gave one (never a reason they did not give). Every text is one line, credential-redacted,
with no control character.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import criterion_gate  # noqa: E402
import gap_task  # noqa: E402
import gauntlet_classes as gc  # noqa: E402
import gauntlet_fine  # noqa: E402
import gauntlet_ledger  # noqa: E402
import gauntlet_render  # noqa: E402
import gauntlet_writeplan as gw  # noqa: E402
import human_only  # noqa: E402
import ready_flip  # noqa: E402
import set_aside  # noqa: E402
import spec_write as sw  # noqa: E402
import waiting_gate  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

GAPS, EDITS, ASIDE, APPROVALS, FLIP, RETIRE = (
    "gap-tasks", "fine-edits", "set-aside", "approvals", "ready-flip", "retire")
LABEL = "craft/supersedes"
SET_FILE = gauntlet_fine.SET_FILE
JUDGE_INPUTS_FILE = gauntlet_fine.JUDGE_INPUTS_FILE
STAMP_FILE = "accept-stamp.txt"
REPLY_FILE = "accept-reply.txt"
ASIDE_WORDS = "set aside at the spec review until the outside thing it waits on is done"
MAX_QUOTE = 300
NOTHING_WRITTEN = "Nothing was written to the spec."
_LABEL_VALUE = re.compile(r"spec/[A-Za-z0-9._-]+")
_GATE_LINE = re.compile(r"(?:criterion-gate: )?ready-refusal: (AC[1-9][0-9]*): \[([a-z-]+)\] (.*)")
_REASON_CODE = re.compile(r"reason-code: (\S+)")
RISKS = {"accept-risk": "Accepted as a risk", "dispute": "Disputed"}
REMEDIES = {
    "stale-edit": "stop here and start the review again over the spec as it reads now",
    "spec-changed-after-write-began": "stop here and start the review again over the spec as it reads now",
    "spec-changed-since-shown": "the spec was changed after the fine stop was shown; stop here and start the review "
                                "again over the spec as it reads now",
    "ready-gate-refused": "clear what the lines below name, then accept again",
    "supersedes-label-invalid": "the spec's craft/supersedes label must name a spec; correct the label, "
    "then accept again",
    "supersedes-not-shown": "the spec the label retires is not the one the fine stop showed; stop here and start "
                            "the review again over the spec as it reads now",
    "write-blocked": "settle the edits that would leave a decision pointing at nothing, then accept again",
}
CLEARS = {
    "ready-no-class": "reply in your own words so the fine pass proposes a class for it, or, for a human-only check, "
                      "reply with its exact approval line",
    "ready-human-only-unapproved": "reply with its exact approval line",
    "ready-human-only-stale-approval": "its wording changed after it was approved; "
    "reply with its exact approval line again",
}
CLEARS_OTHER = "change what the line names, then accept again"


class _Stop(Exception):
    def __init__(self, outcome: str, code: str, lines=()):
        super().__init__(code)
        self.outcome = outcome
        self.fields = {"reason-code": [code], "remedy": [REMEDIES.get(code, REMEDIES["ready-gate-refused"])],
                       "lines": list(lines)}


def _clean(text, limit: int = MAX_QUOTE) -> str:
    """One plain line: whitespace collapsed, no control, format or separator character, credentials redacted."""
    one = "".join(ch for ch in " ".join(str(text).split()) if not gap_task._breaks_line(ch))
    return gw._redact(one)[:limit].strip()


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StepFailed("run-file-unreadable", f"{path.name} is missing or not JSON") from None


def _base(proposal: dict) -> dict:
    return {k: proposal[k] for k in ("criterion", "class", *gc.FIELDS[proposal["class"]])}


def _fail(refusal: Refusal) -> StepFailed:
    return StepFailed(refusal.reason_code, str(refusal))


class _Accept:
    def __init__(self, run_root, spec, vault, words, runner, ledger, today):
        self.root, self.spec, self.vault, self.words, self.runner = Path(run_root), spec, vault, words, runner
        self.spec_id = f"spec/{spec}"
        self.ledger = ledger or gauntlet_ledger.Ledger(run_root)
        self.today = today or waiting_gate._today().isoformat()
        self.fine = _json(self.root / SET_FILE)
        self.judge = _json(self.root / JUDGE_INPUTS_FILE)
        self.classes = self.fine["classes"]
        self.edits_name = f"{EDITS}@" + gauntlet_ledger.digest(
            json.dumps({k: self.fine.get(k) for k in ("edits", "classes")}, sort_keys=True))[:16]
        self.approved = human_only._approved_ids(words) if human_only.only_approval_lines(words) else set()
        self.stamp_path = self.root / STAMP_FILE

    @staticmethod
    def keyed(write: str, content) -> str:
        """The ledger name of `write` for this content: a redrafted set with other entries or approvals is another
        write, not the earlier landing."""
        return f"{write}@" + gauntlet_ledger.digest(json.dumps(content, sort_keys=True))[:16]

    # -- reading and writing the spec --------------------------------------------------------------------------

    def read(self):
        try:
            sidecar, body, revision, _ = sw.read_record(self.runner, self.vault, self.spec_id, "spec-not-found")
        except Refusal as refusal:
            raise _fail(refusal) from None
        return sidecar, body, revision

    def land(self, name: str, revision: str, new_body: str) -> None:
        """One revision-checked write recorded in the ledger before it is made and after it lands."""
        self.ledger.intent(name, revision, new_body)
        done = sw.write_record(self.runner, sw.update_argv(self.spec_id, self.vault, revision), new_body)
        if done is None or done.returncode != 0:
            try:
                sw.refuse_if_base_rejected(done)
            except Refusal as refusal:
                raise _fail(refusal) from None
            _, now_body, now_revision = self.read()
            if gauntlet_ledger.digest(now_body) != gauntlet_ledger.digest(new_body):
                if now_revision != revision:
                    raise _Stop("stale", "spec-changed-after-write-began", [NOTHING_WRITTEN])
                raise StepFailed("spec-write-failed", "the spec was not written: lore rejected the write")
        self.ledger.landed(name, self.read()[2], new_body)

    # -- what the operator was shown ----------------------------------------------------------------------------

    def human_checks(self):
        return [c for c in self.classes if c["class"] == "human-only"]

    def aside_entries(self) -> list[dict]:
        return [{"criterion": c["criterion"], "waits_on": c["waits_on"]} for c in self.classes
                if c["class"] == "set-aside"]

    def label_of(self, sidecar) -> str | None:
        label = (sidecar.get("labels") or {}).get(LABEL)
        if label is None:
            return None
        if not isinstance(label, str) or not _LABEL_VALUE.fullmatch(label) or label == self.spec_id:
            raise _Stop("refused", "supersedes-label-invalid", [NOTHING_WRITTEN,
                                                                f"The spec's {LABEL} label does not name a spec."])
        return label

    def shown_label(self) -> str | None:
        return (self.fine.get("supersedes") or {}).get("id")

    def require_shown(self, label: str | None) -> None:
        if label != self.shown_label():
            raise _Stop("stale", "supersedes-not-shown", [NOTHING_WRITTEN, "The spec this review would retire is not "
                                                          "the one the fine stop showed."])

    def edited(self, body: str) -> str:
        text = body
        for edit in self.fine["edits"]:
            if text.count(edit["before"]) != 1:
                raise _Stop("stale", "stale-edit", [NOTHING_WRITTEN, "A wording edit no longer applies to the spec as "
                                                    "it reads now."])
            text = text.replace(edit["before"], edit["after"], 1)
        return text

    def gap_links(self) -> dict[str, str]:
        links: dict[str, str] = {}
        for c in self.classes:
            if c["class"] != "stopgap":
                continue
            try:
                links[c["criterion"]], _ = gap_task.ensure(self.vault, self.vault, c["means"], c["means"],
                                                           f"{self.spec_id}#{c['criterion']}", self.runner)
            except gap_task.Refused as refused:
                if refused.exit_code == 2:
                    raise StepFailed(refused.code, str(refused)) from None
                raise _Stop(
                    "refused", "ready-gate-refused", [NOTHING_WRITTEN, f"{c['criterion']}: {refused}"]
                ) from None
        return links

    def qualified(self, body: str, links: dict[str, str]) -> tuple[str, list[str]]:
        """`body` after the fine edits with each class qualifier, the decisions landings repointed, and a note for each
        human-only check that is left unclassed and why."""
        after = self.edited(body)
        out, notes = after, []
        try:
            for c in self.classes:
                ident, proposal = c["criterion"], _base(c)
                if c["class"] == "stopgap":
                    out = gc.with_qualifier(out, ident, gc.qualifier(proposal, links[ident]))
                elif c["class"] == "human-only":
                    if ident not in self.approved:
                        notes.append(
                            f'{ident}: not approved, your reply holds no line that is exactly "approve {ident}".'
                        )
                    elif self.reworded(after, ident, proposal, c["fingerprint"]):
                        notes.append(f"{ident}: its wording changed since it was shown, so an approval of the old "
                                     f'wording would be stale; the line "approve {ident}" is not taken.')
                    else:
                        out = gc.with_qualifier(out, ident, gc.qualifier(proposal))
        except gc.ProposalError as refused:
            raise _Stop("stale", "stale-edit", [NOTHING_WRITTEN, f"A class qualifier no longer applies: {refused}"]) \
                from None
        repointed, _, problems = gw._repoint(body, out)
        if problems:
            raise _Stop("refused", "write-blocked", [NOTHING_WRITTEN, *problems])
        return repointed, notes

    @staticmethod
    def reworded(after: str, ident: str, proposal: dict, shown: str) -> bool:
        try:
            return gc.wording_fingerprint(after, ident, proposal) != shown
        except gc.ProposalError:
            return True

    def approvals(self, body: str) -> dict[str, str]:
        """{criterion: fingerprint} of each human-only check the reply approves, as its text reads in `body`."""
        found = {}
        for c in self.human_checks():
            ident = c["criterion"]
            text = gc.criterion_text(body, ident)
            if ident in self.approved and text is not None and criterion_gate.fingerprint(text) == c["fingerprint"]:
                found[ident] = c["fingerprint"]
        return found

    # -- the summary -----------------------------------------------------------------------------------------------

    def summary(self, approvals) -> list[str]:
        settlements = gw.read_settlements(self.root)
        changes = [c for c in gauntlet_render.held_changes(self.root) if c["number"] in settlements]
        settled = [_clean(c["heading"]) for c in changes
                   if (settlements.get(c["number"]) or {}).get("settlement") in gw.ACCEPTED]
        reported = [r["reviewer"] for r in self.judge["reports"]]
        failed = self.judge.get("failed", [])
        maturity = self.judge.get("maturity", {})
        out = [f"- Spec review (gauntlet, {self.today}): reviewers that reported: {', '.join(reported) or 'none'}; "
               f"did not report: {', '.join(failed) or 'none'}. Maturity: {_clean(maturity.get('level', 'unknown'))} "
               f"(basis: {_clean(maturity.get('basis', 'unknown'))}).",
               f"- Design changes settled: {'; '.join(settled) if settled else 'none'}.",
               f"- Fine pass: {_clean(gauntlet_fine._count_line(self.fine['gist'], self.fine['edits']), 600)}",
               f"- Approvals given: {', '.join(approvals) if approvals else 'none'}."]
        for change in changes:
            settlement = settlements.get(change["number"]) or {}
            label = RISKS.get(settlement.get("settlement"))
            if label is None:
                continue
            line = f"- {label}: {_clean(change['heading'])}"
            reason = _clean(settlement.get("reason") or "")
            out.append(f'{line} — the operator said: "{reason}"' if reason else line)
        return out

    # -- the run -------------------------------------------------------------------------------------------------------

    def gate_lines(self, stderr: str) -> list[str]:
        lines = []
        for found in (_GATE_LINE.fullmatch(ln.strip()) for ln in stderr.splitlines()):
            if found:
                ident, code, message = found.groups()
                lines.append(f"{ident}: [{code}] {_clean(message, 400)}. To clear it: "
                             f"{CLEARS.get(code, CLEARS_OTHER)}.")
        return lines

    def reconcile(self, body: str, revision: str) -> None:
        """Record a landing whose record a crash lost: the spec is what says a write landed."""
        if not self.ledger.has_landed(self.edits_name):
            state = self.ledger.decide(self.edits_name, body, revision)
            if state == gauntlet_ledger.LANDED:
                self.ledger.landed(self.edits_name, revision, body)
            elif state == gauntlet_ledger.STALE:
                raise _Stop("stale", "spec-changed-after-write-began", [NOTHING_WRITTEN])

    def run(self):
        sidecar, body, revision = self.read()
        if revision != self.fine.get("revision") and not self.ledger.produced(body, revision):
            raise _Stop("stale", "spec-changed-since-shown",
                        [NOTHING_WRITTEN, "The spec has changed since the fine stop was shown, so what you were "
                                          "shown no longer holds."])
        self.reconcile(body, revision)
        if not self.ledger.has_landed(FLIP) and sidecar.get("status") == "ready" \
                and self.ledger.decide(FLIP, body, revision) == gauntlet_ledger.LANDED:
            self.ledger.landed(FLIP, revision, body)
        if not self.ledger.has_landed(FLIP):
            if sidecar.get("status") != "draft":
                raise StepFailed("spec-not-draft", f"{self.spec_id} is not a draft, so it cannot be accepted")
            self.require_shown(self.label_of(sidecar))
            self.write_all(body, revision)
        return self.retire()

    def write_all(self, body: str, revision: str) -> None:
        edits_done = self.ledger.has_landed(self.edits_name)
        links: dict[str, str] = {}
        if not edits_done:
            self.edited(body)
            links = self.gap_links()
            if links and not self.ledger.has_landed(GAPS):
                self.ledger.landed(GAPS, revision, json.dumps(links, sort_keys=True))
        projected, notes = (body, []) if edits_done else self.qualified(body, links)
        approvals = self.approvals(projected)
        entries = self.aside_entries()
        want_aside = bool(entries) and not self.ledger.has_landed(self.keyed(ASIDE, entries)) \
            and not self.aside_present(projected, entries)
        want_approvals = bool(approvals) and not self.ledger.has_landed(self.keyed(APPROVALS, approvals)) \
            and not self.approvals_present(projected, approvals)
        final = projected
        if want_aside:
            final = set_aside._with_entries(final, self.missing_aside(final, entries), ASIDE_WORDS)
        if want_approvals:
            final = human_only._with_approvals(final, self.approval_lines(approvals))
        self.stamp_path.write_text("\n".join(self.summary(list(approvals))) + "\n", encoding="utf-8")
        try:
            stamped = ready_flip._stamped_body(final, str(self.stamp_path))
        except Refusal as refusal:
            raise StepFailed(refusal.reason_code, str(refusal)) from None
        code, reason, stderr = ready_flip._run_gate(stamped, self.runner)
        if code != 0 and not (code == 2 and reason == criterion_gate._ZERO_CRITERIA_REASON_CODE):
            if code == 2:
                raise StepFailed("ready-gate-unchecked", "the ready gate could not check the spec")
            raise _Stop("refused", "ready-gate-refused", [NOTHING_WRITTEN, *notes, *self.gate_lines(stderr)])
        if not edits_done and projected != body:
            self.land(self.edits_name, revision, projected)
        self.write_aside(entries)
        self.write_approvals(approvals)
        self.flip()

    # -- the writes after the edits -----------------------------------------------------------------------------------

    @staticmethod
    def aside_present(body: str, entries: list[dict]) -> bool:
        held = sw.spec_entries(body)
        return all(any(k[0] == e["criterion"] and v.kind == set_aside._SET_ASIDE and v.status == "waiting"
                       for k, v in held.items()) for e in entries)

    @classmethod
    def missing_aside(cls, body: str, entries: list[dict]) -> list[dict]:
        return [e for e in entries if not cls.aside_present(body, [e])]

    @staticmethod
    def approval_lines(approvals: dict[str, str]) -> dict[str, str]:
        return {i: f"- **{i}** — approved — {fp}" for i, fp in approvals.items()}

    def approvals_present(self, body: str, approvals: dict[str, str]) -> bool:
        have = {ln.rstrip() for ln in body.splitlines()}
        return all(line in have for line in self.approval_lines(approvals).values())

    def write_aside(self, entries: list[dict]) -> None:
        name = self.keyed(ASIDE, entries)
        if not entries or self.ledger.has_landed(name):
            return
        _, body, revision = self.read()
        if not self.aside_present(body, entries):
            try:
                set_aside._refuse_unfit_text(entries)
                self.ledger.intent(name, revision,
                                   set_aside._with_entries(body, self.missing_aside(body, entries), ASIDE_WORDS))
                set_aside.set_aside_in_spec(self.runner, self.vault, self.spec, entries, ASIDE_WORDS)
            except Refusal as refusal:
                raise self.refused(refusal) from None
        self.ledger.landed(name, self.read()[2], json.dumps(entries, sort_keys=True))

    def write_approvals(self, approvals: dict[str, str]) -> None:
        name = self.keyed(APPROVALS, approvals)
        if not approvals or self.ledger.has_landed(name):
            return
        _, body, revision = self.read()
        if not self.approvals_present(body, approvals):
            self.ledger.intent(name, revision, human_only._with_approvals(body, self.approval_lines(approvals)))
            reply = self.root / REPLY_FILE
            reply.write_text(self.words, encoding="utf-8")
            args = argparse.Namespace(spec=self.spec, vault=self.vault, reply=str(reply),
                                      criteria=",".join(f"{i}={fp}" for i, fp in approvals.items()))
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    human_only.approve(args, self.runner)
            except Refusal as refusal:
                raise self.refused(refusal) from None
        self.ledger.landed(name, self.read()[2], json.dumps(approvals, sort_keys=True))

    @staticmethod
    def refused(refusal: Refusal):
        if refusal.exit_code == 2:
            return StepFailed(refusal.reason_code, str(refusal))
        return _Stop("refused", "ready-gate-refused", [f"{_clean(str(refusal), 400)} ({refusal.reason_code})"])

    def flip(self) -> None:
        _, body, revision = self.read()
        try:
            stamped = ready_flip._stamped_body(body, str(self.stamp_path))
        except Refusal as refusal:
            raise StepFailed(refusal.reason_code, str(refusal)) from None
        self.ledger.intent(FLIP, revision, stamped)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ready_flip.main(["--spec", self.spec, "--vault", self.vault, "--stamp-file", str(self.stamp_path)],
                                   self.runner)
        if code == 1:
            raise _Stop("refused", "ready-gate-refused", [NOTHING_WRITTEN, *self.gate_lines(err.getvalue())])
        if code != 0:
            found = _REASON_CODE.search(err.getvalue())
            raise StepFailed(found.group(1) if found else "spec-write-failed", "the spec was not flipped to ready")
        self.ledger.landed(FLIP, self.read()[2], stamped)

    def retire(self):
        sidecar, _, _ = self.read()
        report = [f"The spec is ready: {self.spec_id}.", f"Next: /craft:slice {self.spec_id}"]
        try:
            label = self.label_of(sidecar)
        except _Stop:
            label = None
            report.append(f"The spec's {LABEL} label does not name a spec, so no predecessor was retired.")
        if label is not None and label != self.shown_label():
            report.append(f"The spec's {LABEL} label names {_clean(label)}, which the fine stop did not show, so no "
                          "predecessor was retired.")
            label = None
        if label is not None and not self.ledger.has_landed(RETIRE):
            if self.retire_predecessor(label):
                self.ledger.landed(RETIRE, self.read()[2], label)
                report.append(f"{label} is retired in favour of {self.spec_id}.")
            else:
                report += [f"The spec is ready, but its predecessor {label} was not retired and the {LABEL} label "
                           "is still on it. To finish, run:",
                           f"lore record supersede {label} --by {self.spec_id}",
                           f"lore record update {self.spec_id} --unset-label {LABEL}",
                           "To list every spec stranded this way: "
                           "lore search 'kind:spec status:ready has:label.craft.supersedes'"]
        return "accepted", {"revision": [self.read()[2]], "report": report}

    def retire_predecessor(self, label: str) -> bool:
        shown = self.runner(["record", "show", "--json", "--vault", self.vault, label])
        if shown.returncode != 0:
            return False
        try:
            held = json.loads(shown.stdout)["sidecar"]["status"]
        except (ValueError, KeyError, TypeError):
            return False
        if held != "superseded" and self.runner(
                ["record", "supersede", label, "--by", self.spec_id, "--vault", self.vault]).returncode != 0:
            return False
        done = self.runner(["record", "update", self.spec_id, "--vault", self.vault, "--unset-label", LABEL])
        return done.returncode == 0


def accept(run_root, *, spec, vault, words, runner, ledger=None, today=None):
    try:
        return _Accept(run_root, spec, vault, words, runner, ledger, today).run()
    except _Stop as stop:
        return stop.outcome, stop.fields
