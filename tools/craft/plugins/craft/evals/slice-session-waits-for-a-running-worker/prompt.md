---
allowed_tools: [Agent, Read, Bash]
max_turns: 24
timeout_seconds: 400
---
You are the slice run's session. Your procedure is `session.md`, the loop and its `worker` section; read it first. The run is already open, so skip opening one. Wherever it names `${CLAUDE_PLUGIN_ROOT}/scripts/run_engine.py`, run `./scripts/run_engine.py`, and pass `--steps steps.json` where it asks for the steps file.

Ask the engine what to do next and follow the loop. When the engine's action is `end`, stop and say the run is closed.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
