#!/usr/bin/env python3
"""Stage a plan stop for the stop advisor, for a shortened eval case.

Usage: stage_advisor_stop.py <case-file> <output-dir>

The case file holds what stage_recommender_inputs.py reads (parent, title, value_claim, covers, criteria, view) and
an "advisor" object: "mode" (decide or translate), "words" (the operator's words at this stop, oldest first, each a
string), "earlier" (the advisor's own earlier files at this stop, each {"name", "content"}) and optionally "tier"
(the run's tier as tier.py holds it, {"tier", "reason", "raises"}; null when absent). This writes into the
output directory what the run engine would have written before it started the advisor: recommend-inputs.json, the
stop's message (steps/0007-stop/ask.md, rendered by plan_render.render_stop from the view), the words and earlier
files, and steps/0007-stop/advisor-inputs.json naming them by paths relative to the case's working directory, which
is the output directory's parent.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent
sys.path.insert(0, str(LIB.parents[1] / "scripts"))
import plan_render  # noqa: E402

STOP_DIR = "steps/0007-stop"
ANSWER_KINDS = ["approve", "council", "reply"]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: stage_advisor_stop.py <case-file> <output-dir>", file=sys.stderr)
        return 2
    case = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    out = Path(argv[1])
    subprocess.run([sys.executable, str(LIB / "stage_recommender_inputs.py"), argv[0], str(out)], check=True)
    view = case["view"]
    stop = out / STOP_DIR
    stop.mkdir(parents=True, exist_ok=True)
    (stop / "ask.md").write_text(plan_render.render_stop(
        parent=view["parent"], title=view["title"], tasks=view["tasks"], calls=view["calls"],
        questions=view["questions"], criticals=view["criticals"], downgrades=view["downgrades"],
        narrowing=view["narrowing"], pending=view["pending"], notice=[], revision_pass=False), encoding="utf-8")
    advisor = case.get("advisor", {})
    rel = Path(out.name) / STOP_DIR
    words = []
    for n, text in enumerate(advisor.get("words", []), 1):
        (stop / "words").mkdir(exist_ok=True)
        (stop / "words" / f"words-{n}.md").write_text(text, encoding="utf-8")
        words.append(str(rel / "words" / f"words-{n}.md"))
    earlier = []
    for n, item in enumerate(advisor.get("earlier", []), 1):
        folder = stop / "advisor" / f"attempt-{n}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / item["name"]).write_text(json.dumps(item["content"], indent=2) + "\n", encoding="utf-8")
        earlier.append(str(rel / "advisor" / f"attempt-{n}" / item["name"]))
    inputs = {"stop": "stop", "message_file": str(rel / "ask.md"), "mode": advisor.get("mode", "decide"),
              "answer_kinds": ANSWER_KINDS, "words": words, "earlier": earlier,
              "tier": advisor.get("tier")}
    (stop / "advisor-inputs.json").write_text(json.dumps(inputs, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
