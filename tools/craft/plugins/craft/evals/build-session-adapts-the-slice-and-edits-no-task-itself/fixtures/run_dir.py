#!/usr/bin/env python3
"""Stand-in for run_dir.py open. Logs the call; an adapt run for the spec `exports` opens as `adapt-1`."""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
with (here / "calls.log").open("a") as f:
    f.write("run_dir " + " ".join(args) + "\n")
state_file = here / "state.json"
state = json.loads(state_file.read_text())
if args[:1] == ["open"] and "--ritual" in args and args[args.index("--ritual") + 1] == "adapt" and \
        "--spec" in args and args[args.index("--spec") + 1] == "exports":
    state["adapt_open"] = True
    state_file.write_text(json.dumps(state))
    print("run: adapt-1")
elif args[:1] == ["open"]:
    print("run: build-2")
else:
    sys.stderr.write("run_dir.py: reason: unknown command\nreason-code: bad-command\n")
    sys.exit(2)
