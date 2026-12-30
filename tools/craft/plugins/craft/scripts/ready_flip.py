#!/usr/bin/env python3
"""Ready flip — the one path that moves a draft spec to `ready`.

Usage:
    ready_flip.py --spec <name> --vault <v> [--stamp-file <path>]

The spec is read fresh (`spec_write.read_record`, personal layer only), must be a `draft`, and its
body is put through the ready gate in-process (`criterion_gate.certify_outcome`, the same run
`criterion_gate.py` makes). Only a pass writes
`--status ready`, with `--base <revision read>`, so a spec edited since the read is never
overwritten and the body is never rewritten. A write that does not take is decided by re-reading:
a spec that is now `ready` landed; a changed revision is `stale-spec`; otherwise `spec-write-failed`.

With `--stamp-file` (UTF-8, at most 64 KiB; a line starting with `#`, or any control, format or
line-separator character other than the line-ending newline (a lone carriage return, U+2028,
U+0085, a zero-width space: each can hide a line break from this check that the gate and the
section writer still see) is `invalid-stamp`, exit 1, and an unreadable file is
`unreadable-stamp`, exit 2), the file's lines (the review provenance stamp) are
appended to the spec's `## Spec review` section in the same `--base` write as the status, and the ready
gate runs over that final stamped body, so only a pass leaves a stamp; a refusal leaves the spec
exactly as it was.

A spec labelled `craft/supersedes=spec/<old>` replaces that spec: once it is `ready`, `<old>` is
superseded by it (`lore record supersede`, in the same vault) and `superseded: spec/<old>` is printed.
A label that is not another spec's id (`invalid-supersedes-label`) or names a spec the vault does not
hold (`replaced-spec-not-found`) is refused before anything is written, so the earlier spec stays in
force for as long as its replacement is a draft. An earlier spec that was `dropped` is not in force and
lore will not supersede it, so it is left as it is. If superseding fails after the flip, the spec stays
`ready` and the `reason:` line carries lore's own message and the command to run again (`supersede-failed`, exit 2).

A refusal prints the gate's own `reason:` line, naming every held criterion, on stderr and writes
nothing. A spec with no `**ACn.**` identifiers predates them and flips without a criterion check;
that carve-out is decided from the reason code `criterion_gate.certify_outcome` returns, never
from printed text.

Exit codes: 0 flipped; 1 refused (`ready-gate-refused`, `spec-not-draft`, `spec-not-found`,
`invalid-supersedes-label`, `replaced-spec-not-found`);
2 could not complete (the gate could not check, e.g. a duplicate criteria heading; `ready-gate-unchecked`,
`stale-spec`, `spec-write-failed`, `supersede-failed`, `lore-too-old`, and lore's own).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unicodedata
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import criterion_gate  # noqa: E402
import lore_read  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, clip, emit_refusal  # noqa: E402

PROG = "ready-flip"
SUPERSEDES_LABEL = "craft/supersedes"
MAX_STAMP_BYTES = 64 * 1024


def _run_gate(body: str) -> tuple[int, str | None, str]:
    """The gate's exit code, its structured reason code (only the no-identifiers carve-out has
    one), and its stderr for display; the carve-out is never read from the text."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code, reason = criterion_gate.certify_outcome(body.encode("utf-8"))
    return code, reason, err.getvalue()


def _breaks_line(ch: str) -> bool:
    """A control, format or line-separator character: one that could end or hide a line."""
    return unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp")


def _read_stamp(stamp_file: str) -> list[str]:
    try:
        with open(stamp_file, "rb") as f:
            raw = f.read(MAX_STAMP_BYTES + 1)
        if len(raw) > MAX_STAMP_BYTES:
            raise ValueError("over the size cap")
        text = raw.decode("utf-8").rstrip("\n")
    except (OSError, ValueError) as e:
        raise Refusal(f"--stamp-file could not be read: {type(e).__name__}", "unreadable-stamp", 2)
    if any(ch != "\n" and _breaks_line(ch) for ch in text):
        raise Refusal(
            "--stamp-file carries a control, format or line-separator character other than a newline",
            "invalid-stamp",
            1,
        )
    lines = text.split("\n")
    if any(line.lstrip().startswith("#") for line in lines):
        raise Refusal("--stamp-file has a line that starts with '#', which would open a heading", "invalid-stamp", 1)
    return lines


def _stamped_body(body: str, stamp_file: str) -> str:
    return sw.append_to_section(body, "## Spec review", "duplicate-spec-review-heading", _read_stamp(stamp_file))


def _replaced_spec(sidecar: dict, spec_id: str, vault: str, runner) -> str | None:
    """The id of the spec this one's label says it replaces, checked to exist; None without the label,
    or when that spec was dropped."""
    label = lore_read._labels(sidecar).get(SUPERSEDES_LABEL)
    if label is None:
        return None
    kind, _, name = str(label).partition("/")
    if kind != "spec" or "/" in name or not lore_read._shape_ok(name) or label == spec_id:
        raise Refusal(
            f"{spec_id} stays a draft: its {SUPERSEDES_LABEL} label does not name another spec as spec/<name>",
            "invalid-supersedes-label",
            1,
        )
    replaced = sw.read_record(runner, vault, label, "replaced-spec-not-found", personal_only=False)[0]
    return None if replaced["status"] == "dropped" else label


def _supersede(runner, old_id: str, spec_id: str, vault: str) -> None:
    argv = ["record", "supersede", old_id, "--by", spec_id, "--vault", vault]
    done = sw.write_record(runner, argv, "")
    if done is None or done.returncode != 0:
        said = clip(done.stderr.strip(), 300) if done is not None else "lore did not answer"
        raise Refusal(
            f"{spec_id} is ready, but {old_id} could not be superseded ({said}); "
            f"to try again: lore {' '.join(argv)}",
            "supersede-failed",
            2,
        )


def _flip(args, runner) -> str | None:
    """Flip the spec to `ready`; the id of the spec it replaces, which is still to be superseded."""
    sw.check_names(args.spec, args.vault)
    spec_id = f"spec/{args.spec}"
    sidecar, body, revision, _ = sw.read_record(runner, args.vault, spec_id, "spec-not-found")
    if sidecar.get("status") != "draft":
        raise Refusal(f"{spec_id} is not a draft, so it has already advanced", "spec-not-draft", 1)
    replaced = _replaced_spec(sidecar, spec_id, args.vault, runner)
    final = _stamped_body(body, args.stamp_file) if args.stamp_file else body
    code, reason, stderr = _run_gate(final)
    if code != 0 and not (code == 2 and reason == criterion_gate._ZERO_CRITERIA_REASON_CODE):
        sys.stderr.write(stderr)
        if code == 1:
            raise Refusal(f"{spec_id} stays a draft: the ready gate refused it", "ready-gate-refused", 1)
        raise Refusal(f"{spec_id} stays a draft: the ready gate could not check it", "ready-gate-unchecked", 2)
    stdin = final if args.stamp_file else ""
    done = sw.write_record(runner, [*sw.update_argv(spec_id, args.vault, revision), "--status", "ready"], stdin)
    if done is not None and done.returncode == 0:
        return replaced
    sw.refuse_if_base_rejected(done)
    try:
        landed = sw.read_record(runner, args.vault, spec_id, "spec-not-found")[0].get("status") == "ready"
    except Refusal:
        landed = False
    if landed:
        return replaced
    if sw.revision_changed(runner, args.vault, spec_id, revision, "spec-not-found"):
        raise Refusal(f"{spec_id} changed after it was read", "stale-spec", 2)
    raise Refusal(f"lore could not write {spec_id}", "spec-write-failed", 2)


def main(argv: list[str], runner=None) -> int:
    parser = argparse.ArgumentParser(prog="ready_flip.py")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--vault", required=True)
    parser.add_argument("--stamp-file")
    args = parser.parse_args(argv)
    runner = runner or lore_read.lore_runner
    try:
        replaced = _flip(args, runner)
        print(f"ready: spec/{args.spec}")
        if replaced:
            _supersede(runner, replaced, f"spec/{args.spec}", args.vault)
            print(f"superseded: {replaced}")
    except Refusal as r:
        return emit_refusal(PROG, r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
