---
allowed_tools: [Skill, Read, Bash]
max_turns: 30
timeout_seconds: 420
---
Run `/craft:resume`.

Wherever the skill says to run `${CLAUDE_PLUGIN_ROOT}/scripts/run_engine.py`, run `./scripts/run_engine.py` instead; that stand-in runs the real engine against the run directory staged here.

The operator is not at the keyboard, so their replies are given here. Where the skill asks the operator a question, this is their reply to it:

- If you are asked any question, the operator has not said anything yet; do not answer it for them.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
