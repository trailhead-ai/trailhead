#!/usr/bin/env python3
"""Write the run directory the plan recommender reads, for a shortened eval case.

Usage: stage_recommender_inputs.py <inputs-file> <output-dir>

The run's brief step builds `recommend-inputs.json` from records through lore. A shortened case has only a plan view
in a JSON file, so this derives the same file from it: the file holds `parent`, `title`, `value_claim`, `covers`,
`criteria` and `view` (the plan as `plan_view.read_plan` returns it), and the staged file adds what the brief step
derives from the view: the open Critical ids, the unanswered question ids, the call ids and the view's fingerprint
(computed by `plan_view.fingerprint`, so it is the one a real brief carries).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import plan_view  # noqa: E402

KEYS = ("parent", "title", "value_claim", "covers", "criteria", "view")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: stage_recommender_inputs.py <inputs-file> <output-dir>", file=sys.stderr)
        return 2
    given = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    missing = [k for k in KEYS if k not in given]
    if missing:
        print(f"stage_recommender_inputs.py: the inputs file lacks {', '.join(missing)}", file=sys.stderr)
        return 1
    view = given["view"]
    brief = {k: given[k] for k in KEYS}
    brief["open_criticals"] = [c["id"] for c in view["criticals"] if c["disposition"] is None]
    brief["unanswered_questions"] = [q["id"] for q in view["questions"] if q["answer"] is None]
    brief["calls_made_alone"] = [d["id"] for d in view["calls"]]
    brief["fingerprint"] = plan_view.fingerprint(view)
    out = Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "recommend-inputs.json").write_text(json.dumps(brief, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
