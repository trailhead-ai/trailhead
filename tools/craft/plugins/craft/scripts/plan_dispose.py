#!/usr/bin/env python3
"""Plan dispose: the plan step file's `dispose` script step. It reads the operator's whole reply at the stop (the
grammar
is plan_reply.py's), records the disposition of every Critical the reply names on the parent in one write, and says
whether anything is left for a revision.

    plan_dispose.py --parent P --reply FILE --shown FILE

`P` is the slice parent's task name, bare or `task/<name>`. `FILE` after `--reply` holds the operator's stored words
and `FILE` after `--shown` the stop message the operator was shown; the run's step adapter finds both through the
run's own log and checks the hashes the log recorded, never taking a path from a worker.

A Critical line `C<n> accept|dispute|fix ...` writes `accepted-as-risk: <words>` (`accepted-as-risk: accepted` without
words), `disputed: <words>` or `fix requested: <words>` as the Critical's disposition, the words as the operator wrote
them (surrounding white space trimmed, credential-like text redacted and control characters escaped, as every
operator word written to the parent is) and no unattended marker: only the operator's reply makes one. It lands on the
Critical's latest line in `## Council Review`, in the suffix form plan_council.py documents. Every Critical of the
reply is written in the one parent write; a reply with no Critical line writes nothing.

The reply is checked whole before anything is written, and every problem is reported at once: what plan_reply.parse
finds in the text, a Critical the records do not hold (or hold no line of that the section can take a disposition on),
a Critical the stop does not show (`shown_ids`), a Critical that already has a disposition, and a question or call
the plan does not hold.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr
`plan_dispose.py: reason-code: ...`) is a script that could not run or a write that failed.

    disposed  the reply held only `accept` and `dispute` lines, now recorded: `parent: task/<name>` and, per Critical in
              reply order, `critical: C<n>`, `title: <the Critical's title>` and `disposition: <what was written>`
              (the title is repeated so the next stop shows what was recorded against what). Back to the stop.
    revise    the reply also holds an answer, an override, a change or a `fix` line, so a revision follows; the same
              lines (none when the reply names no Critical).
    stale     the parent changed after it was read; nothing was written.
    refused   nothing written; `reason-code: bad-reply`, one `problem: line <n>: <what>` per problem, in line order,
              the `form:` line and a `remedy:`.

`shown_ids(message)` reads the ids a stop message shows: each line that begins `- C<n>. ` is one. The stop's
renderer keeps every other line of its message from beginning that way.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import covers_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import markdown_section  # noqa: E402
import plan_apply  # noqa: E402
import plan_council  # noqa: E402
import plan_reply  # noqa: E402
import plan_write  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe  # noqa: E402

PROG = "plan_dispose.py"
_SHOWN = re.compile(r"^- (C[1-9][0-9]*)\. ", re.MULTILINE)
_WRITTEN = {"accept": "accepted-as-risk", "dispute": "disputed", "fix": "fix requested"}
_ACCEPTED = "accepted"
REMEDY = f"send the whole reply again, {plan_reply.FORM}"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def shown_ids(message: str) -> list[str]:
    return _SHOWN.findall(message)


def _refused(problems: list[tuple[int, str]]) -> tuple[str, list[str]]:
    return "refused", ["reason-code: bad-reply", *(f"problem: line {n}: {what}" for n, what in sorted(problems)),
                       f"form: {plan_reply.FORM}", f"remedy: {REMEDY}"]


def _latest_line(lines: list[str], masked: list[bool], span: tuple[int, int], ident: str) -> int | None:
    """Index of the line `read_criticals` takes as the Critical's current state: the last one in a `*Critical:*`
    block of the section."""
    block, found = None, None
    for i in range(span[0] + 1, span[1]):
        if masked[i]:
            continue
        heading = plan_council._BLOCK.match(lines[i])
        if heading:
            block = heading.group(1)
            continue
        row = plan_council._CRITICAL.match(lines[i]) if block == "Critical" else None
        if row and row.group(1) == ident:
            found = i
    return found


def _problems(parsed: plan_reply.Reply, current: dict, shown: set[str], plan: dict | None) -> list[tuple[int, str]]:
    problems = list(parsed.problems)
    for c in parsed.criticals:
        if c.id not in current:
            problems.append((c.line, f"{c.id} is not a Critical the council review holds"))
        elif c.id not in shown:
            problems.append((c.line, f"{c.id} is not shown by the stop you answered"))
        elif current[c.id]["disposition"] is not None:
            problems.append((c.line, f"{c.id} already has a disposition"))
    if plan is not None:
        for ids, held, what in ((parsed.answers, {q["id"] for q in plan["questions"]}, "a question"),
                                (parsed.overrides, {d["id"] for d in plan["decisions"]}, "a call")):
            problems += [(parsed.lines[i], f"{i} is not {what} the plan holds") for i in ids if i not in held]
    return problems


def _council_span(lines: list[str], masked: list[bool]) -> tuple[int, int]:
    try:
        return markdown_section.section_range(lines, masked, plan_council.SECTION, "duplicate-council-review-heading")
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 2)


def run(runner, parent: str, reply: str, shown: str) -> tuple[str, list[str]]:
    name = parent.removeprefix("task/")
    sw.check_names(name)
    parsed = plan_reply.parse(reply)
    read = plan_write._read_parent(runner, name)
    current = {c["id"]: c for c in plan_council.read_criticals(read.body)}
    plan = plan_apply.read_current(runner, name).plan if parsed.answers or parsed.overrides else None
    problems = _problems(parsed, current, set(shown_ids(shown)), plan)
    lines, masked = markdown_section.split_body(read.body)
    span = _council_span(lines, masked) if parsed.criticals else None
    written: list[tuple[str, str]] = []
    for c in parsed.criticals:
        if c.id not in current:
            continue
        at = _latest_line(lines, masked, span, c.id)
        if at is None:
            problems.append((c.line, f"{c.id} has no line in the council review a disposition can be written on"))
            continue
        disposition = f"{_WRITTEN[c.verb]}: {safe(c.words) if c.words else _ACCEPTED}"
        lines[at] = f"{lines[at].rstrip()} — *Disposition:* `{disposition}`"
        written.append((c.id, disposition))
    if problems:
        return _refused(problems)
    parent_id = f"task/{name}"
    if written:
        done = sw.write_record(runner, sw.update_argv(parent_id, read.vault, read.revision), "\n".join(lines))
        if done is None or done.returncode != 0:
            sw.refuse_if_base_rejected(done)
            if sw.revision_changed(runner, read.vault, parent_id, read.revision, "parent-not-found"):
                return "stale", ["changed: the parent changed after it was read", "remedy: reply again"]
            raise Refusal(f"lore could not write {parent_id}", "parent-write-failed", 2)
    return ("revise" if parsed.asks_for_revision else "disposed"), [
        f"parent: {parent_id}",
        *(f"{key}: {value}" for ident, disposition in written
          for key, value in (("critical", ident), ("title", current[ident]["title"]), ("disposition", disposition)))]


def _read(path: str, what: str) -> str:
    try:
        return Path(path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refusal(f"the {what} file could not be read", "unreadable-input", 2) from None


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
        ap.add_argument("--parent", required=True)
        ap.add_argument("--reply", required=True)
        ap.add_argument("--shown", required=True)
        args = ap.parse_args(argv)
        reply = _read(args.reply, "reply")
        outcome, lines = run(runner, args.parent, reply, _read(args.shown, "shown"))
    except Refusal as r:
        return emit_refusal(PROG, r)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome}")
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
