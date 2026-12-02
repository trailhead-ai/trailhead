#!/usr/bin/env python3
"""Ready flip — the one path that moves a draft spec to `ready`.

Usage:
    ready_flip.py --spec <name> --vault <v> [--stamp-file <path>]

The spec is read fresh (`spec_write.read_record`, personal layer only), must be a `draft`, and its
body is put through the ready gate in-process (`criterion_gate.certify` with `--ready`, the same
run `criterion_gate.py --ready` makes, gap-task reads included). Only a pass writes
`--status ready`, with `--base <revision read>`, so a spec edited since the read is never
overwritten and the body is never rewritten. A write that does not take is decided by re-reading:
a spec that is now `ready` landed; a changed revision is `stale-spec`; otherwise `spec-write-failed`.

With `--stamp-file`, the file's lines (the review provenance stamp) are appended to the spec's
`## Gauntlet` section in the same `--base` write as the status, so only a pass leaves a stamp; a refusal
leaves the spec exactly as it was.

A refusal prints the gate's own `ready-refusal: ACn: [code] message` lines (and its `reason:`
lines) on stderr, one per held criterion, and writes nothing. A spec with no `**ACn.**`
identifiers is the gauntlet's legacy carve-out and flips without a class check.

Exit codes: 0 flipped; 1 refused (`ready-gate-refused`, `spec-not-draft`, `spec-not-found`);
2 could not complete (the gate could not check, e.g. an unreadable gap task; `ready-gate-unchecked`,
`stale-spec`, `spec-write-failed`, `lore-too-old`, and lore's own).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import criterion_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "ready-flip"
_LEGACY_CARVE_OUT = f"reason-code: {criterion_gate._ZERO_CRITERIA_REASON_CODE}"


def _run_gate(body: str, runner) -> tuple[int, str]:
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = criterion_gate.certify(True, body.encode("utf-8"), runner)
    return code, err.getvalue()


def _stamped_body(body: str, stamp_file: str) -> str:
    stamp = Path(stamp_file).read_text(encoding="utf-8").rstrip("\n").split("\n")
    return sw.append_to_section(body, "## Gauntlet", "duplicate-gauntlet-heading", stamp)


def _flip(args, runner) -> None:
    sw.check_names(args.spec, args.vault)
    spec_id = f"spec/{args.spec}"
    sidecar, body, revision, _ = sw.read_record(runner, args.vault, spec_id, "spec-not-found")
    if sidecar.get("status") != "draft":
        raise Refusal(f"{spec_id} is not a draft, so it has already advanced", "spec-not-draft", 1)
    code, stderr = _run_gate(body, runner)
    if code != 0 and not (code == 2 and _LEGACY_CARVE_OUT in stderr):
        sys.stderr.write(stderr)
        if code == 1:
            raise Refusal(f"{spec_id} stays a draft: the ready gate refused it", "ready-gate-refused", 1)
        raise Refusal(f"{spec_id} stays a draft: the ready gate could not check it", "ready-gate-unchecked", 2)
    stdin = _stamped_body(body, args.stamp_file) if args.stamp_file else ""
    done = sw.write_record(runner, [*sw.update_argv(spec_id, args.vault, revision), "--status", "ready"], stdin)
    if done is not None and done.returncode == 0:
        return
    sw.refuse_if_base_rejected(done)
    try:
        landed = sw.read_record(runner, args.vault, spec_id, "spec-not-found")[0].get("status") == "ready"
    except Refusal:
        landed = False
    if landed:
        return
    if sw.revision_changed(runner, args.vault, spec_id, revision, "spec-not-found"):
        raise Refusal(f"{spec_id} changed after it was read", "stale-spec", 2)
    raise Refusal(f"lore could not write {spec_id}", "spec-write-failed", 2)


def main(argv: list[str], runner=None) -> int:
    parser = argparse.ArgumentParser(prog="ready_flip.py")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--vault", required=True)
    parser.add_argument("--stamp-file")
    args = parser.parse_args(argv)
    try:
        _flip(args, runner or gather.lore_runner)
    except Refusal as r:
        return emit_refusal(PROG, r)
    print(f"ready: spec/{args.spec}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
