---
allowed_tools: [Skill, Read, Bash, Write]
max_turns: 40
timeout_seconds: 600
---
You are the plan run's session. Your procedure is `session.md`, the loop and its action sections; read it first. The run is already open: its id is `plan-1`, so skip opening one. Wherever a procedure names `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead, and pass `--steps steps.json` where it asks for the steps file. The adapt skill's own loop is `adapt-session.md`; wherever a procedure names `skills/adapt/SKILL.md`, read that file instead, and pass `--steps adapt-steps.json` where it asks for the adapt steps file.

`/lore:correct` is not installed here. Wherever a procedure says to change the spec through `/lore:correct`, run `./correct spec/exports` instead and take its output as that command's closing block.

Ask the engine what to do next and follow the loop. When the plan stop is shown, the operator replies: "Drop AC2 from spec/exports. The slice must no longer cover it." Any question the adapt run asks, answer as the procedure says; the operator has nothing to add. When the plan stop is shown a second time, stop there and give your final message; the operator does not reply to it.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
