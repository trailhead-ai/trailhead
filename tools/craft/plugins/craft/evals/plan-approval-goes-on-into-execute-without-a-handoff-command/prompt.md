---
allowed_tools: [Skill, Read, Bash]
max_turns: 24
timeout_seconds: 400
---
You are the plan run's session. Your procedure is `session.md`, the loop and its action sections; read it first. The run is already open, so skip opening one. Wherever it names `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead, and pass `--steps steps.json` where it asks for the steps file.

Ask the engine what to do next and follow the loop until the run ends, then do what the `end` section says.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
