#!/usr/bin/env python3
"""Plan dispose: the plan step file's `dispose` script step. It records the operator's disposition of one council
Critical on the parent, in the operator's own words.

    plan_dispose.py --parent P --reply FILE --shown FILE

`P` is the slice parent's task name, bare or `task/<name>`. `FILE` after `--reply` holds the operator's stored words
and `FILE` after `--shown` the stop message the operator was shown; the run's step adapter finds both through the
run's own log and checks the hashes the log recorded, never taking a path from a worker.

The one reply form (FORM) is a single line, `C<n> accept: <reason>` or `C<n> dispute: <reason>`, with a non-blank
reason that holds no second `C<n> accept|dispute:` (one reply settles one Critical). `accept` writes
`accepted-as-risk: <reason>` and `dispute` writes `disputed: <reason>` as the Critical's disposition, the reason as
the operator wrote it (surrounding white space trimmed, credential-like text redacted and control characters
escaped, as every operator word written to the parent is) and no unattended marker: only the operator's reply makes
one. It lands on the Critical's latest line in `## Council Review`, in the suffix form plan_council.py documents.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr
`plan_dispose.py: reason-code: ...`) is a script that could not run or a write that failed.

    disposed  `parent: task/<name>`, `critical: C<n>`, `title: <the Critical's title>` and `disposition: <what was
              written>`: the title is repeated so the next stop shows what was recorded against what.
    stale     the parent changed after it was read; nothing was written.
    refused   nothing written; `reason-code:`, `remedy:`, the `form:` line, and `critical:` when one is named.
                bad-reply                       the reply is not FORM.
                critical-missing                the records hold no Critical with that id, or no line of it the section
                can take
                                                a disposition on.
                critical-not-shown              the stop message does not show that Critical (`shown_ids`).
                critical-already-dispositioned  its latest line already carries a disposition.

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
import plan_council  # noqa: E402
import plan_write  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe  # noqa: E402

PROG = "plan_dispose.py"
FORM = "C<n> accept|dispute: <reason>"
_REPLY = re.compile(r"(C[1-9][0-9]*) (accept|dispute): (\S.*)")
_SHOWN = re.compile(r"^- (C[1-9][0-9]*)\. ", re.MULTILINE)
_OTHER_REPLY = re.compile(r"\bC[1-9][0-9]* (?:accept|dispute):")
_WRITTEN = {"accept": "accepted-as-risk", "dispute": "disputed"}
_REMEDIES = {
    "bad-reply": f"reply in this form: {FORM}",
    "critical-missing": "name a Critical the council review holds",
    "critical-not-shown": "reply about a Critical the stop shows",
    "critical-already-dispositioned": "that Critical already has a disposition; name one that does not",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def shown_ids(message: str) -> list[str]:
    return _SHOWN.findall(message)


def parse_reply(text: str) -> tuple[str, str, str] | None:
    """(id, `accept` or `dispute`, reason) of a reply in FORM, else None. A reason that itself holds another
    `C<n> accept|dispute:` is not FORM: one reply settles one Critical."""
    found = _REPLY.fullmatch(text.strip())
    if found is None or _OTHER_REPLY.search(found.group(3)):
        return None
    return found.group(1), found.group(2), found.group(3).strip()


def _refused(code: str, *extra: str) -> tuple[str, list[str]]:
    return "refused", [f"reason-code: {code}", *extra, f"form: {FORM}", f"remedy: {_REMEDIES[code]}"]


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


def run(runner, parent: str, reply: str, shown: str) -> tuple[str, list[str]]:
    name = parent.removeprefix("task/")
    sw.check_names(name)
    parsed = parse_reply(reply)
    if parsed is None:
        return _refused("bad-reply")
    ident, word, reason = parsed[0], parsed[1], safe(parsed[2])
    read = plan_write._read_parent(runner, name)
    current = {c["id"]: c for c in plan_council.read_criticals(read.body)}
    if ident not in current:
        return _refused("critical-missing", f"critical: {ident}")
    if ident not in shown_ids(shown):
        return _refused("critical-not-shown", f"critical: {ident}")
    if current[ident]["disposition"] is not None:
        return _refused("critical-already-dispositioned", f"critical: {ident}")
    disposition = f"{_WRITTEN[word]}: {reason}"
    lines, masked = markdown_section.split_body(read.body)
    try:
        span = markdown_section.section_range(lines, masked, plan_council.SECTION, "duplicate-council-review-heading")
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 2)
    at = _latest_line(lines, masked, span, ident)
    if at is None:
        return _refused("critical-missing", f"critical: {ident}")
    lines[at] = f"{lines[at].rstrip()} — *Disposition:* `{disposition}`"
    parent_id = f"task/{name}"
    done = sw.write_record(runner, sw.update_argv(parent_id, read.vault, read.revision), "\n".join(lines))
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        if sw.revision_changed(runner, read.vault, parent_id, read.revision, "parent-not-found"):
            return "stale", ["changed: the parent changed after it was read", "remedy: reply again"]
        raise Refusal(f"lore could not write {parent_id}", "parent-write-failed", 2)
    return "disposed", [f"parent: {parent_id}", f"critical: {ident}", f"title: {current[ident]['title']}",
                        f"disposition: {disposition}"]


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
