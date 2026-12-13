#!/usr/bin/env python3
"""Human-only approvals — writes the operator's approval of human-only criteria onto a draft spec.

Usage:
    human_only.py fingerprint --spec <name> --vault <v> --criteria ACn[,ACm]
    human_only.py approve --spec <name> --vault <v> --criteria ACn=<fingerprint>[,ACm=<fingerprint>] \\
        --reply <file>

`fingerprint` reads the spec fresh and prints one line, `ACn=<fingerprint>[,ACm=<fingerprint>]`
(`criterion_gate.fingerprint` of each criterion's current bullet text): the gauntlet computes it when
it presents a human-only criterion to the operator and passes it back to `approve`. Exit 1 with
`unknown-criterion` when the spec has no such criterion.

`approve` binds an approval to the text the operator saw: `--criteria` pairs each id with the
fingerprint shown. When any named criterion's current text fingerprints differently, the whole call
is refused with `stale-criterion` (exit 1) and nothing is written.

`--reply` is a file holding the operator's own reply. Criterion ACn is approved only when some line of
the reply, after trimming surrounding whitespace and trailing punctuation (`.,;:!?`), is exactly
`approve ACn` (case does not matter), or a list of ids: `approve AC4, AC5`, `approve AC4 and AC5`.
Anything else approves nothing: a bare mention (`AC7`), `go`, `approve AC7, not AC9`,
`do not approve AC7` and `no. approve AC7` are not that line, and `AC7` is approved by neither
`approve AC17` nor `approve AC70`. Nothing else in the reply is interpreted, so the caller puts
exactly the criterion to the operator and passes their reply unedited. Named limit: a
session that writes the reply file itself can approve, as a forged passed answer can; the spec
review has no unattended mode, so the command is reached attended.

An approval is the line `- **ACn** — approved — <fingerprint>` under `## Human-only approvals`,
the fingerprint being `criterion_gate.fingerprint` of the criterion's current bullet text (the one
`--criteria` carried), so rewording the criterion voids it. A stale line for the criterion is replaced
in place; a current one leaves the spec unwritten. Before the write the drafted body is run through the ready gate
(`criterion_gate.certify_ready`) and every named criterion must come out `human-only`: a
criterion that is undeclared, set aside, machine-verified, or states a stopgap or no class is
`not-human-only`.

The spec is read fresh (`spec_write.read_record`, personal layer only: a shared-layer `show`
XML-escapes the body), must be a `draft`, and is written with `--base <revision read>`; a write
that does not take is decided by re-reading (landed, `stale-spec` or `spec-write-failed`).

Stdout on success: one `approved: ACn` per approved criterion, then one `left unapproved: ACn` per
criterion the reply did not name. A reply naming none of them writes nothing: the
`left unapproved:` lines are printed and the command refuses.

Exit codes: 0 done; 1 refused (stable `reason-code:` on stderr: `invalid-arguments`,
`reply-names-no-criterion`, `spec-not-draft`, `not-human-only`, `stale-criterion`,
`unknown-criterion`, plus `spec_write`'s); 2 could not complete (`unreadable-reply`, `stale-spec`,
`spec-write-failed`, `lore-too-old`, `duplicate-human-only-approvals-heading`,
`ready-approvals-unreadable`, `waiting-unreadable`, and lore's own).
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
import criterion_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import markdown_section  # noqa: E402
import spec_write as sw  # noqa: E402
import waiting  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "human-only"
MAX_REPLY_BYTES = 64 * 1024
_ID_RE = re.compile(r"AC[1-9][0-9]{0,8}")
_PAIR_RE = re.compile(r"(AC[1-9][0-9]{0,8})=([0-9a-f]{64})")
_APPROVE_LINE_RE = re.compile(
    rf"approve\s+({_ID_RE.pattern}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+){_ID_RE.pattern})*)", re.IGNORECASE
)
_LIST_SEPARATOR_RE = re.compile(r"\s*,\s*(?:and\s+)?|\s+and\s+", re.IGNORECASE)
_TRAILING = " \t.,;:!?"
_DUPLICATE = criterion_gate.READY_DUPLICATE_APPROVALS_HEADING


def _parse_ids(criteria: str) -> list[str]:
    ids = criteria.split(",")
    if not all(_ID_RE.fullmatch(i) for i in ids):
        raise Refusal("--criteria must be a comma-separated list of ACn ids", "invalid-arguments", 1)
    return list(dict.fromkeys(ids))


def _parse_pairs(criteria: str) -> dict[str, str]:
    matches = [_PAIR_RE.fullmatch(p) for p in criteria.split(",")]
    if not all(matches):
        raise Refusal("--criteria must be a comma-separated list of ACn=<fingerprint> pairs", "invalid-arguments", 1)
    return {m.group(1): m.group(2) for m in matches if m}


def _read_reply(path: str) -> str:
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_REPLY_BYTES + 1)
        if len(raw) > MAX_REPLY_BYTES:
            raise ValueError("over the size cap")
        return raw.decode("utf-8")
    except (OSError, ValueError) as e:
        raise Refusal(f"--reply could not be read: {type(e).__name__}", "unreadable-reply", 2)


def _approved_ids(reply: str) -> set[str]:
    """The ids on lines that are exactly an approve line, after trimming whitespace and trailing punctuation."""
    approved: set[str] = set()
    for line in reply.splitlines():
        m = _APPROVE_LINE_RE.fullmatch(line.strip().rstrip(_TRAILING))
        if m:
            approved.update(i.upper() for i in _LIST_SEPARATOR_RE.split(m.group(1)))
    return approved


def only_approval_lines(reply: str) -> bool:
    """Whether `reply` holds at least one approve line and nothing else but blank lines."""
    lines = [ln for ln in reply.splitlines() if ln.strip()]
    return bool(lines) and all(_APPROVE_LINE_RE.fullmatch(ln.strip().rstrip(_TRAILING)) for ln in lines)


def _with_approvals(body: str, lines_by_id: dict[str, str]) -> str:
    lines, masked = markdown_section.split_body(body)
    located = markdown_section.section_range(lines, masked, criterion_gate.APPROVALS_HEADING, _DUPLICATE)
    pending = dict(lines_by_id)
    changed = False
    if located is not None:
        start, end = located
        for i in range(start + 1, end):
            if masked[i]:
                continue
            m = criterion_gate._APPROVAL_RE.match(lines[i].rstrip())
            if m and m.group(1) in pending:
                new = pending.pop(m.group(1))
                changed = changed or lines[i].rstrip() != new
                lines[i] = new
    drafted = "\n".join(lines)
    if pending:
        return sw.append_to_section(drafted, criterion_gate.APPROVALS_HEADING, _DUPLICATE, list(pending.values()))
    return drafted if changed else body


def _criterion_texts(body: str) -> dict[str, str]:
    try:
        return {i: text for i, text in covers_gate.parse_criteria_with_text(body) if i is not None}
    except covers_gate.DuplicateHeadingError as e:
        raise Refusal(str(e), e.reason_code, 2)
    except ValueError as e:
        raise Refusal(f"the spec's criteria could not be read: {e}", "criteria-unreadable", 2)


def _draft(body: str, named: list[str], shown: dict[str, str]) -> str:
    texts = _criterion_texts(body)
    stale = [i for i, fp in shown.items() if i in texts and criterion_gate.fingerprint(texts[i]) != fp]
    if stale:
        raise Refusal(f"{', '.join(stale)} changed since the operator saw it — present it again", "stale-criterion", 1)
    for identifier in named:
        if identifier not in texts:
            raise Refusal(f"{identifier} is not a criterion of the spec", "not-human-only", 1)
    try:
        drafted = _with_approvals(
            body,
            {i: f"- **{i}** — approved — {criterion_gate.fingerprint(texts[i])}" for i in named},
        )
        result = criterion_gate.certify_ready(drafted)
    except covers_gate.DuplicateHeadingError as e:
        raise Refusal(str(e), _DUPLICATE, 2)
    except waiting.WaitingParseError:
        raise Refusal("the spec's '## Waiting' section does not parse", "waiting-unreadable", 2)
    if any(r.code == criterion_gate.READY_APPROVAL_MALFORMED for r in result.refusals):
        raise Refusal(
            "the spec's '## Human-only approvals' section is unreadable — repair it with a direct edit",
            criterion_gate.READY_APPROVAL_MALFORMED,
            2,
        )
    classes = dict(result.classes)
    for identifier in named:
        if classes.get(identifier) != "human-only":
            raise Refusal(
                f"{identifier} does not carry a *Human-only: ...* qualifier as its one class",
                "not-human-only",
                1,
            )
    return drafted


def _write(runner, vault: str, spec_id: str, body: str, revision: str, drafted: str) -> None:
    done = sw.write_record(runner, sw.update_argv(spec_id, vault, revision), drafted)
    if done is not None and done.returncode == 0:
        return
    sw.refuse_if_base_rejected(done)
    try:
        if sw.read_record(runner, vault, spec_id, "spec-not-found")[1] == drafted:
            return
    except Refusal:
        pass
    if sw.revision_changed(runner, vault, spec_id, revision, "spec-not-found"):
        raise Refusal(f"{spec_id} changed after it was read", "stale-spec", 2)
    raise Refusal(f"lore could not write {spec_id}", "spec-write-failed", 2)


def fingerprint(args, runner) -> int:
    sw.check_names(args.spec, args.vault)
    ids = _parse_ids(args.criteria)
    body = sw.read_record(runner, args.vault, f"spec/{args.spec}", "spec-not-found")[1]
    texts = _criterion_texts(body)
    missing = [i for i in ids if i not in texts]
    if missing:
        raise Refusal(f"the spec has no criterion {', '.join(missing)}", "unknown-criterion", 1)
    print(",".join(f"{i}={criterion_gate.fingerprint(texts[i])}" for i in ids))
    return 0


def approve(args, runner) -> int:
    sw.check_names(args.spec, args.vault)
    shown = _parse_pairs(args.criteria)
    ids = list(shown)
    reply = _read_reply(args.reply)
    approved = _approved_ids(reply)
    named = [i for i in ids if i in approved]
    left = [i for i in ids if i not in named]
    if not named:
        for i in left:
            print(f"left unapproved: {i}")
        raise Refusal("the reply names none of the criteria", "reply-names-no-criterion", 1)
    spec_id = f"spec/{args.spec}"
    sidecar, body, revision, _ = sw.read_record(runner, args.vault, spec_id, "spec-not-found")
    if sidecar.get("status") != "draft":
        raise Refusal(f"{spec_id} is not a draft, so its approvals are frozen", "spec-not-draft", 1)
    drafted = _draft(body, named, shown)
    if drafted != body:
        _write(runner, args.vault, spec_id, body, revision, drafted)
    for i in named:
        print(f"approved: {i}")
    for i in left:
        print(f"left unapproved: {i}")
    return 0


def main(argv: list[str], runner=None) -> int:
    parser = argparse.ArgumentParser(prog="human_only.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("fingerprint", help="print ACn=<fingerprint> for criteria as the spec reads now")
    p.add_argument("--spec", required=True)
    p.add_argument("--vault", required=True)
    p.add_argument("--criteria", required=True)
    p = sub.add_parser("approve", help="write the operator's approval of human-only criteria")
    p.add_argument("--spec", required=True)
    p.add_argument("--vault", required=True)
    p.add_argument("--criteria", required=True)
    p.add_argument("--reply", required=True)
    args = parser.parse_args(argv)
    try:
        return (fingerprint if args.command == "fingerprint" else approve)(args, runner or gather.lore_runner)
    except Refusal as r:
        return emit_refusal(PROG, r)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
