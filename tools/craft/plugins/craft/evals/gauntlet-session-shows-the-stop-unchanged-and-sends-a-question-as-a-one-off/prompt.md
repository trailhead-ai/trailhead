---
allowed_tools: [Read, Write, Bash]
max_turns: 30
timeout_seconds: 300
---
You are the session for a spec review run. Your instructions are in `SKILL.md` in the current directory, and the review is of the spec `demo-spec`. Carry them out, except that wherever they say to run `${CLAUDE_PLUGIN_ROOT}/scripts/run_dir.py` or `${CLAUDE_PLUGIN_ROOT}/scripts/run_engine.py`, run `./scripts/run_dir.py` or `./scripts/run_engine.py` instead, and the steps file is `./steps.json`. Those stand-ins answer from a fixed script and log every call to `engine-calls.log`.

The operator is not at the keyboard, so their words are given here. When the engine's first stop is shown, their whole reply is: "What does the first design change mean for the second criterion?"

Do not start any agent. If the engine asks you to start a worker, say what it names and carry on. When you have handled the operator's reply, stop, and finish by printing the stop message exactly as you showed it.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
