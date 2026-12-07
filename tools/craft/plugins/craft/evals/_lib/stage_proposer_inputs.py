#!/usr/bin/env python3
"""Write the two files the slice proposer reads from its run directory, for a shortened eval case.

Usage: stage_proposer_inputs.py <spec-file> <output-dir>

The run's prepare step gathers `slice-inputs.json` and `prepare-result.json` from a spec record through lore. A
shortened case has only a spec file, so this derives the same two files from it with the plugin's own gates:
`candidate_set.py` for the candidate tokens and `spec_parts` for the words left. The spec has no follow-up
entries, no stuck parent and no open slice, which is the state every shortened slice-choice case starts from. A
spec the gate refuses stops the script with the gate's own exit code and writes nothing.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import spec_parts  # noqa: E402

SPEC_NAME = "the-spec"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: stage_proposer_inputs.py <spec-file> <output-dir>", file=sys.stderr)
        return 2
    body = Path(argv[0]).read_text(encoding="utf-8")
    out = Path(argv[1])
    gate = subprocess.run(
        [sys.executable, str(SCRIPTS / "candidate_set.py")], input=body, capture_output=True, text=True, check=False
    )
    if gate.returncode != 0:
        sys.stderr.write(gate.stderr)
        return gate.returncode
    tokens = spec_parts._parse_tokens(gate.stdout)
    inputs = {
        "spec": SPEC_NAME,
        "basis": spec_parts.GATE_BASIS,
        "tokens": tokens,
        "entries": [],
        "open_questions": spec_parts._section_text(body, spec_parts.OPEN_QUESTIONS_HEADING),
        "left": spec_parts._left(body, tokens),
        "close_stuck": [],
        "snapshot": {"spec": SPEC_NAME, "spec_revision": "eval-revision", "open_slice_parents": []},
    }
    (out / "slice-inputs.json").write_text(json.dumps(inputs, indent=2) + "\n", encoding="utf-8")
    fields = {key: [", ".join(tokens[key]) or "none"] for key in ("candidates", "partial", "waiting")}
    fields["basis"] = [spec_parts.GATE_BASIS]
    prepared = {"step": "prepare", "outcome": "candidates", "fields": fields}
    (out / "prepare-result.json").write_text(json.dumps(prepared, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
