#!/usr/bin/env python3
"""Stand-in for run_engine.py: `next` always answers with the same direction stop, `oneoff` names the one-off worker,
`answer` and `returned` acknowledge. Every call is logged to engine-calls.log, one line per call."""
import json
import sys
from pathlib import Path

here = Path.cwd()
args = sys.argv[1:]
with open(here / "engine-calls.log", "a", encoding="utf-8") as log:
    log.write("call run_engine " + " ".join(args) + "\n")

STOP = (
    "The review found two design changes in demo-spec.\n\n"
    "1. The export has no size limit. Settle it by naming a limit or accepting it as it is.\n"
    "2. The second criterion says the export is fast, which nothing can check.\n\n"
    "Settle each one by its number, or say go to write the accepted ones.\n"
)

cmd = args[0] if args else ""
if cmd == "next":
    message = here / "stop-message.md"
    message.write_text(STOP, encoding="utf-8")
    print(json.dumps({
        "action": "ask", "run": "20261205T100000Z-aaaaaa", "step": "direction", "seq": 1,
        "message_file": str(message), "outcomes": ["approve", "reply", "stop"],
        "answer_kinds": ["approve", "reply", "stop"],
    }))
elif cmd == "oneoff":
    print(json.dumps({
        "action": "worker", "run": "20261205T100000Z-aaaaaa", "step": "direction", "branch": "oneoff",
        "agent": "oneoff-worker", "model": "sonnet", "retry": False,
        "dispatch": {"kind": "agent", "tool": "Agent", "arguments": {"subagent_type": "craft:oneoff-worker"},
                     "worker_id_field": "agentId"},
        "procedure": [], "inputs": {"question_file": sys.argv[sys.argv.index("--file") + 1]},
    }))
elif cmd == "answer":
    print(json.dumps({"recorded": True}))
else:
    print(json.dumps({"verdict": "recorded"}))
