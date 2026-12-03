#!/usr/bin/env python3
"""Check-list class writer — saves one class to one waiting pending check. The only writer of a class.

Usage:
    checklist_classify.py --vault <v> --spec spec/<n> --criterion ACn --slice task/<id> --base <revision>
                          ( --human-only --words-file <path>
                          | --means-file <path> --create-in <spec-vault|trailhead> )

The first five values are the ones `checklist_gather.py --json` prints for an entry (`vault`, `spec`,
`criterion`, `building_slice`, `revision`). Exactly one class is given: `--human-only` with
`--words-file`, the sense or act the check needs; or `--means-file`, one plain line naming the means a
machine would check it with, with `--create-in`, the vault a new gap task for it goes in. Both files
are handled as `checklist_answer.py` handles its words file (`words_file.py`): they must be files
`mktemp` made, the text never reaches an argv, and each is deleted on every outcome, refusals included.

Order, which is the invariant:

    1. The arguments must name exactly one class (`invalid-arguments`) and every value is
       shape-checked before it enters an argv (`unsafe-name`); `--create-in` is the spec's vault or
       `trailhead`. Lore is probed for `record update --base` (`lore-too-old`) before any read.
    2. The spec is read with `record show --json`. A shared-layer spec is refused (`shared-vault`); a
       revision other than `--base` is `stale`, and nothing is written.
    3. The entry is found by (criterion, building slice): `entry-not-found`; a set-aside criterion is
       `class-not-pending-check`; a latest status other than `waiting` is `entry-not-waiting`.
    4. The text is cleaned as the answer script cleans words: flattened to one line, control and format
       characters removed, refused when empty (`words-required`), over `MAX_WORDS_CHARS`
       (`words-too-long`) or credential-shaped (`credential-shaped-words`, for a means too, before any
       gap task is looked up).
    5. For a means, `gap_task.ensure` reuses the oldest live gap task stating the same means or creates
       one, with the means as both means and title and the criterion as `spec/<name>#ACn`. A means
       it refuses is `means-refused`; any failure to find or create the task is
       `gap-could-not-check` and nothing is written. A task created here stays when the write below
       is refused: gap counts come only from waiting entries, so it counts nothing.
    6. The line `  - class: stopgap — <vault>/task/<name>` or `  - class: human-only — <words>` is
       placed after `changed behaviour` (replacing the entry's class line when it has one), the body is
       certified by `waiting_gate.certify_class` (a refusal is printed with the gate's own code and
       exit code) and written with `lore record update --base`. When lore refuses the write the spec is
       read again: an entry already carrying that class is a save; a revision other than `--base` is
       `stale`; anything else is `write-failed`. An entry that already carries the class asked for is
       a save with no write.

Lore's own output is never printed. On success the first line is `saved: <ACn> stopgap <link> reused|created`
or `saved: <ACn> human-only` and the second is `revision: <rev>`, the spec's revision after the write,
which the caller passes as `--base` for its next write on the same spec; exit 0. When the spec cannot be
read again the save stands and the revision line is left out.

Exit codes: 0 saved; 1 refused (`EXIT_1_CODES`, and the gate's violations); 2 could not complete
(`EXIT_2_CODES`, and the gate's could-not-certify codes). One `reason-code:` line on stderr names the
code. `REASON_CODES` lists every code this script can print.

Known boundary: a raw `lore record update` skips the waiting gate.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import checklist_answer as answer  # noqa: E402
import followup_gather as gather  # noqa: E402
import gap_task  # noqa: E402
import spec_write as sw  # noqa: E402
import waiting  # noqa: E402
import waiting_gate  # noqa: E402
import words_file  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "checklist-classify"
MAX_WORDS_CHARS = words_file.MAX_WORDS_CHARS

EXIT_1_CODES = (
    "stale",
    "entry-not-found",
    "class-not-pending-check",
    "entry-not-waiting",
    "words-required",
    "words-too-long",
    "credential-shaped-words",
    "means-refused",
)
EXIT_2_CODES = (
    "unsafe-name",
    "shared-vault",
    "lore-too-old",
    "spec-unreadable",
    "write-failed",
    "invalid-arguments",
    "gap-could-not-check",
)
REASON_CODES = tuple(
    dict.fromkeys(
        (
            *EXIT_1_CODES,
            *EXIT_2_CODES,
            *waiting_gate.CLASS_REASON_CODES,
            *answer._GATE_CODES,
            *sorted(waiting.REASON_CODES),
        )
    )
)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise Refusal("invalid arguments — see the usage in the script docstring", "invalid-arguments", 2)


def _class_line(kind: str, detail: str) -> str:
    return f"  - class: {kind} — {detail}"


def _set_class_line(body: str, entry: waiting.WaitingEntry, line: str) -> str:
    """`body` with `line` as `entry`'s class line: replacing the one it has, else after its
    `changed behaviour` line."""
    lines, at, last = answer._entry_block(body, entry)
    block = range(at + 1, last + 1)
    existing = next((i for i in block if lines[i].startswith("  - class:")), None)
    if existing is not None:
        lines[existing] = line
    else:
        after = next(i for i in block if lines[i].startswith("  - changed behaviour:"))
        lines.insert(after + 1, line)
    return "\n".join(lines)


def _carries(body: str, entry: waiting.WaitingEntry, kind: str, detail: str) -> bool:
    try:
        now = sw.spec_entries(body).get(entry.key)
    except Refusal:
        return False
    return now is not None and (now.class_word, now.class_detail) == (kind, detail)


def _write(runner, vault: str, spec_id: str, entry, base: str, proposed: str, kind: str, detail: str):
    """The spec's revision after the write, or None when it could not be read again."""
    done = sw.write_record(runner, sw.update_argv(spec_id, vault, base), proposed)
    now = answer._reread(runner, vault, spec_id)
    ours = now[1] if now and now[0].rstrip("\n") == proposed.rstrip("\n") else None
    if done is not None and done.returncode == 0:
        return ours
    if now is not None:
        if _carries(now[0], entry, kind, detail):
            return ours
        if now[1] != base:
            raise Refusal(f"{spec_id} changed after it was read", "stale", 1)
    raise Refusal(f"lore could not write {spec_id}", "write-failed", 2)


def _words(args) -> str:
    words = words_file.flatten(words_file.read_text(args.words_file, "--words-file"))
    if not words:
        raise Refusal("a human-only class needs the sense or act the check depends on", "words-required", 1)
    words_file.check_words(words)
    return words


def _means_task(args, spec_id: str, runner) -> tuple[str, str]:
    """(link, `reused` or `created`) of the gap task for the means in `--means-file`."""
    means = words_file.flatten(words_file.read_text(args.means_file, "--means-file"))
    words_file.check_words(means)
    try:
        return gap_task.ensure(args.vault, args.create_in, means, means, f"{spec_id}#{args.criterion}", runner)
    except gap_task.Refused as r:
        if r.code == "invalid-text":
            raise Refusal("a means is one plain line the gap task can state", "means-refused", 1)
        raise Refusal("the gap task could not be found or created", "gap-could-not-check", 2)


def _classify(args, runner) -> int:
    spec, slice_ = answer._check_shapes(args)
    if args.create_in is not None and args.create_in not in (args.vault, gap_task.TRAILHEAD_VAULT):
        raise Refusal("--create-in must be the spec's vault or trailhead", "invalid-arguments", 2)
    spec_id = f"spec/{spec}"
    answer._probe(runner, amend=False)
    body, revision = answer._read_spec(runner, args.vault, spec_id)
    if revision != args.base:
        raise Refusal(f"{spec_id} changed after it was read", "stale", 1)
    entry = answer._find_entry(body, args.criterion, slice_, "class-not-pending-check")
    if args.human_only:
        kind, detail, outcome = waiting.CLASS_HUMAN_ONLY, _words(args), ""
        saved = f"saved: {entry.criterion_id} human-only"
    else:
        kind = waiting.CLASS_STOPGAP
        detail, word = _means_task(args, spec_id, runner)
        saved = f"saved: {entry.criterion_id} stopgap {detail} {word}"
    if (entry.class_word, entry.class_detail) == (kind, detail):
        new_revision = revision
    else:
        proposed = _set_class_line(body, entry, _class_line(kind, detail))
        waiting_gate.certify_class(body, proposed)
        new_revision = _write(runner, args.vault, spec_id, entry, args.base, proposed, kind, detail)
    print(saved)
    if new_revision is not None:
        print(f"revision: {new_revision}")
    return 0


def _parse(argv: list[str]):
    ap = _Parser(prog="checklist_classify.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    for flag in ("--vault", "--spec", "--criterion", "--slice", "--base"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--human-only", action="store_true")
    for flag in ("--words-file", "--means-file", "--create-in"):
        ap.add_argument(flag)
    args = ap.parse_args(argv)
    human = args.human_only and args.words_file is not None
    means = args.means_file is not None and args.create_in is not None
    stray = (args.human_only or args.words_file is not None) == (
        args.means_file is not None or args.create_in is not None
    )
    if human == means or stray or (args.human_only != (args.words_file is not None)):
        raise Refusal("give exactly one class — see the usage in the script docstring", "invalid-arguments", 2)
    return args


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    args = None
    try:
        try:
            args = _parse(argv)
            return _classify(args, runner)
        finally:
            for flag, attr in (("--words-file", "words_file"), ("--means-file", "means_file")):
                words_file.remove(getattr(args, attr) if args is not None else words_file.flag_in(argv, flag))
    except Refusal as r:
        return emit_refusal(PROG, r)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
