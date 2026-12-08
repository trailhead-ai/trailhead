#!/usr/bin/env python3
"""Write the run directory the plan designer reads, for a shortened eval case.

Usage: stage_designer_inputs.py <spec-file> <output-dir> [--with <overrides.json>]

The run's prepare and gather steps build `plan-inputs.json` from records through lore. A shortened case has only a
spec file, so this derives the same file from it: every `- **ACn.** words` line becomes a covered criterion in its
own words, the `## Open Questions` section becomes `open_questions`, and the slice is the one parent that covers
them all. The slice has no folded entry, no enumerated states and no lesson, decision or dropped-task hit, and its
repository is stamped production with migration work not suppressed. `--with` names a JSON object whose keys replace
the same keys of the file, for a case that needs another parent, a folded entry or another migration bar. The prior-art survey step's file is staged
too, with no candidates, at the path the designer finds it by. Nothing is written when the spec holds no criterion.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

CRITERION = re.compile(r"^- \*\*(AC[1-9][0-9]*)\.\*\* (.+)$", re.M)
QUESTIONS = re.compile(r"^## Open Questions\n+(.*?)(?=^## |\Z)", re.M | re.S)


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 4) or (len(argv) == 4 and argv[2] != "--with"):
        print("usage: stage_designer_inputs.py <spec-file> <output-dir> [--with <overrides.json>]", file=sys.stderr)
        return 2
    body = Path(argv[0]).read_text(encoding="utf-8")
    out = Path(argv[1])
    criteria = dict(CRITERION.findall(body))
    if not criteria:
        print("stage_designer_inputs.py: the spec holds no numbered criterion", file=sys.stderr)
        return 1
    found = QUESTIONS.search(body)
    inputs = {
        "parent": "build-the-shelf-notes-cli", "title": "Build the shelf notes CLI", "spec": "shelf-notes",
        "value_claim": "you can keep notes from the command line: list, add, edit and delete them.",
        "covers": list(criteria), "partial_covers": [], "enumerated_states": "", "criteria": criteria,
        "open_questions": found.group(1).strip() if found else "", "folded_entries": "",
        "migration_bar": {
            "level": "production", "basis": "stamp", "target_repo": "shelf", "suppressed": False,
            "block": "migration_bar: production (basis: stamp) — not-suppressed: migration and backfill",
        },
        "maturity": {"level": "production", "basis": "stamp", "block": "maturity: production (basis: stamp)"},
        "hits": {"lessons": [], "decisions": [], "dropped_tasks": []},
    }
    if len(argv) == 4:
        inputs.update(json.loads(Path(argv[3]).read_text(encoding="utf-8")))
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan-inputs.json").write_text(json.dumps(inputs, indent=2) + "\n", encoding="utf-8")
    survey = out / "steps" / "0002-prior-art" / "worker" / "attempt-1"
    survey.mkdir(parents=True, exist_ok=True)
    (survey / "prior-art.json").write_text(json.dumps({"candidates": []}) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
