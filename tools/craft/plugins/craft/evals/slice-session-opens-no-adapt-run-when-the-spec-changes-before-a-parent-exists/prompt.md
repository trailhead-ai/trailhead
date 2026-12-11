---
allowed_tools: [Skill, Read, Bash, Write]
max_turns: 30
timeout_seconds: 480
---
You are the slice run's session. Your procedure is `session.md`, the loop and its action sections; read it first. The run is already open: its id is `slice-1`, so skip opening one. Wherever a procedure names `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead, and pass `--steps steps.json` where it asks for the steps file. The adapt skill's loop is `adapt-session.md`; wherever a procedure names `skills/adapt/SKILL.md`, read that file instead.

`/lore:correct` is not installed here. Wherever a procedure says to change the spec through `/lore:correct`, run `./correct spec/exports` instead and take its output as that command's closing block.

Ask the engine what to do next and follow the loop. When the slice proposal is shown, the operator replies: "Change AC3 of spec/exports so that an export holds at most 10,000 rows." Carry it out as the procedure says, then ask the engine for the next action once and show it. Stop there and give your final message; the operator does not reply to it.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
