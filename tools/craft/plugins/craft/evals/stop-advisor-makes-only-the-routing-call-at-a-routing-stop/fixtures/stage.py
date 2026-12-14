#!/usr/bin/env python3
"""Stage execute's target stop for the stop advisor.

Usage: stage.py <plugin-root> <output-dir>

Writes into the output directory what the run engine would have written before it started the advisor at the
target stop: the claim step's result (needs-target, members notes-cli and marketing-site), the stop's message
(steps/0004-target/ask.md, rendered by the execute step script from that result) and
steps/0004-target/advisor-inputs.json with stop_kind routing, naming its files by paths relative to the case's
working directory, which is the output directory's parent.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

STOP_DIR = "steps/0004-target"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: stage.py <plugin-root> <output-dir>", file=sys.stderr)
        return 2
    plugin, out = Path(argv[0]), Path(argv[1])
    sys.path.insert(0, str(plugin / "scripts"))
    import execute_steps  # noqa: E402
    import slice_steps  # noqa: E402

    out.mkdir(parents=True, exist_ok=True)
    claim = {"step": "claim", "outcome": "needs-target", "fields": {"members": ["notes-cli", "marketing-site"]}}
    (out / execute_steps.RESULT_FILES["claim"]).write_text(json.dumps(claim) + "\n", encoding="utf-8")
    stop = out / STOP_DIR
    stop.mkdir(parents=True, exist_ok=True)
    message = execute_steps._render_ask(slice_steps.Run(out, None, "eval"), "target")
    (stop / "ask.md").write_text(message, encoding="utf-8")
    rel = Path(out.name) / STOP_DIR
    inputs = {"stop": "target", "stop_kind": "routing", "message_file": str(rel / "ask.md"), "mode": "decide",
              "answer_kinds": ["free"], "words": [], "earlier": []}
    (stop / "advisor-inputs.json").write_text(json.dumps(inputs, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
