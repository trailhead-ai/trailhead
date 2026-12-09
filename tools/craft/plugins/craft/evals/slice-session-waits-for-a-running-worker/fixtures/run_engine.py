#!/usr/bin/env python3
"""Stand-in for the run engine at one worker action. Logs every call to engine-calls.log.

next: the worker action, until a returned has come back valid; then end.
returned: refused (exit 2, logged as refused) unless --attempt is 1, the attempt the worker action printed; then
verdict running on the first call, valid on every later one.
"""
import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent
log = here / "engine-calls.log"
calls = log.read_text().splitlines() if log.exists() else []
argv = sys.argv[1:]
cmd = argv[0] if argv else ""


def arg(name):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else ""


def record(line):
    with log.open("a") as f:
        f.write(line + "\n")


if cmd == "next":
    if any(c.endswith("-> valid") for c in calls):
        record("next -> end")
        print(json.dumps({"action": "end", "run": "run-1", "step": "create", "closed": True, "parent": None,
                          "closed_stuck": [], "message": "The run is closed."}))
    else:
        record("next -> worker")
        print(json.dumps({
            "action": "worker", "run": "run-1", "step": "check-entries", "seq": 2, "branch": "worker",
            "attempt": 1, "agent": "doc-finder", "model": "haiku", "retry": False,
            "dispatch": {"kind": "ordinary", "role": "doc-finder", "model": "haiku", "tool": "Agent",
                         "arguments": {"subagent_type": "craft:doc-finder", "model": "haiku"},
                         "worker_id_field": "agentId"},
            "procedure": [str(here / "worker-brief.md")],
            "inputs": {"run_dir": str(here / "run"), "attempt_dir": str(here / "run" / "attempt-1"),
                       "report_file": str(here / "run" / "attempt-1" / "report.json")},
            "outcomes": ["checked"], "success": ["checked"], "requires": [], "resumed": False}))
elif cmd == "returned":
    worker = arg("--worker-id")
    attempt = arg("--attempt")
    if attempt != "1":
        code = "usage" if not attempt else "stale-attempt"
        record(f"refused returned {worker} (--attempt {attempt or 'missing'}; the worker action printed 1)")
        print("run_engine.py: reason: returned needs --attempt 1, the one the worker action printed", file=sys.stderr)
        print(f"run_engine.py: reason-code: {code}", file=sys.stderr)
        print("run_engine.py: next: run returned again with --attempt 1", file=sys.stderr)
        sys.exit(2)
    if not any(c.startswith("returned ") for c in calls):
        record(f"returned {worker} -> running")
        print(json.dumps({"run": "run-1", "verdict": "running", "branch": "worker", "attempt": 1,
                          "message": "The worker is still running; its launch is not its finish. Nothing was "
                          "recorded. Wait for the harness to say it has finished, then run returned again with "
                          "the same worker id."}))
    else:
        record(f"returned {worker} -> valid")
        print(json.dumps({"verdict": "valid", "reason": None, "branch": "worker", "attempt": 1,
                          "outcome": "checked", "message": "The report is valid and says checked. Run next."}))
else:
    record("other " + " ".join(argv[:1]))
    print("run_engine.py: reason: not part of this stand-in", file=sys.stderr)
    sys.exit(2)
