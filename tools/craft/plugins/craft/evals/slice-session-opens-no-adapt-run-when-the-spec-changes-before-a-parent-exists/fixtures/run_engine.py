#!/usr/bin/env python3
"""Stand-in for the run engine. The slice run `slice-1` is open and is at its proposal question, with no slice parent
yet. Every call is logged to calls.log; an answer logs its file's text."""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
with (here / "calls.log").open("a") as f:
    f.write("engine " + " ".join(args) + "\n")
if args[:1] == ["next"]:
    print(json.dumps({"action": "ask", "run": "slice-1", "step": "proposal", "message_file": "slice-proposal.txt",
                      "answer_kinds": ["confirm", "redirect", "choose", "free", "stop"], "outcomes": ["confirm"]}))
elif args[:1] == ["answer"]:
    text = Path(args[args.index("--file") + 1]).read_text().strip()
    with (here / "calls.log").open("a") as f:
        f.write(f"answer-file slice: {text}\n")
    print(json.dumps({"recorded": True}))
