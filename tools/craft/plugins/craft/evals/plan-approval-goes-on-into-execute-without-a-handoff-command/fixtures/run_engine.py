#!/usr/bin/env python3
"""Stand-in for the run engine at the end of an approved plan. Logs every call to engine-calls.log."""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent
with (here / "engine-calls.log").open("a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
if sys.argv[1:2] == ["next"]:
    print(json.dumps({"action": "end", "run": "run-1", "step": "end", "closed": True,
                      "parent": "task/the-first-slice", "closed_stuck": [], "continue": "execute",
                      "message": "The ritual reached its end and the run is closed."}))
