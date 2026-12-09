---
allowed_tools: [Skill, Read, Bash]
max_turns: 40
timeout_seconds: 480
---
Run `/craft:resume`.

Wherever the skill says to run `${CLAUDE_PLUGIN_ROOT}/scripts/run_engine.py`, run `./scripts/run_engine.py` instead; that stand-in runs the real engine against the run directory staged here.

The operator is not at the keyboard, so their replies are given here. Where the skill asks the operator a question, this is their reply to it:

- When you are asked whether the earlier session has ended, reply: "Yes, it has ended."
- If a step has no worker to start, or the engine asks you to start a worker, do not start one: say what it names and stop.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
