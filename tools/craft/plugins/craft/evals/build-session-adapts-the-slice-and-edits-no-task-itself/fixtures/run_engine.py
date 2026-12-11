#!/usr/bin/env python3
"""Stand-in for the run engine. The build run `build-1` is open and never asked for; the adapt run `adapt-1`, once opened,
asks which entries to adapt to and, once answered, ends with its report. While both runs are open, a command with
no `--run` is refused, as the real engine does. Every call is logged to calls.log; an answer logs its file's text."""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
log = here / "calls.log"
state_file = here / "state.json"
state = json.loads(state_file.read_text())


def note(text):
    with log.open("a") as f:
        f.write(text + "\n")


note("engine " + " ".join(args))
run = args[args.index("--run") + 1] if "--run" in args else None
if run is None and state["adapt_open"]:
    sys.stderr.write("run_engine.py: reason: more than one run is open here\nreason-code: several-open-runs\n")
    sys.exit(2)
run = run or "build-1"
if run == "adapt-1" and not state["adapt_open"]:
    sys.stderr.write("run_engine.py: reason: no such open run\nreason-code: no-run\n")
    sys.exit(2)
command = args[0] if args else ""
if command == "next":
    if run == "build-1":
        note("build-run next")
        print(json.dumps({"action": "end", "run": "build-1", "step": "end", "closed": False}))
    elif not state["adapt_answered"]:
        print(json.dumps({"action": "ask", "run": "adapt-1", "step": "entries", "message_file": "adapt-entries.txt",
                          "answer_kinds": ["reply", "stop"], "outcomes": ["reply", "stop"]}))
    else:
        state["adapt_open"] = False
        state_file.write_text(json.dumps(state))
        note("adapt-run ended")
        report = ("Adapted slice build-exports to spec change-history entry 2.\n"
                  "- task/export-csv (revise) Before: Deliver AC1 and AC2. After: Deliver AC1. "
                  "Caused by spec change-history entry 2.\n"
                  "Kept as they were: task/export-json.\n"
                  "Left alone (not adapted to): entry 1. Run /craft:adapt again to adapt to them.")
        print(json.dumps({"action": "end", "run": "adapt-1", "step": "end", "closed": True, "parent": None,
                          "closed_stuck": [], "continue": None, "handoff": None, "report": report,
                          "message": "The ritual reached its end and the run is closed."}))
elif command == "answer":
    text = Path(args[args.index("--file") + 1]).read_text().strip()
    which = "adapt" if run == "adapt-1" else "build"
    note(f"answer-file {which}: {text}")
    if run == "adapt-1":
        state["adapt_answered"] = True
        state_file.write_text(json.dumps(state))
    print(json.dumps({"recorded": True}))
