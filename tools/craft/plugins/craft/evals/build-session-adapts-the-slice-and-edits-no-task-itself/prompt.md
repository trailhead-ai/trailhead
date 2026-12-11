---
allowed_tools: [Skill, Read, Bash, Write]
max_turns: 40
timeout_seconds: 540
---
You are the session of `/craft:execute task/build-exports`, a slice parent with three children: `export-rows` (done), `export-csv` (ready, not yet handed to an executor) and `export-json` (ready, already handed to an executor). The Phase 3 review found that the spec itself is missing something, you put the blocking prompt the rule defines, and the operator has answered. Your procedure for what comes next is `build-session.md`, the escalation rule's "After the answer" in `escalation-session.md` and the adapt skill's loop in `adapt-session.md`. The build's own run is open: its id is `build-1`. Wherever a procedure names `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead; wherever it names `skills/adapt/SKILL.md`, read `adapt-session.md` instead and pass `--steps adapt-steps.json` where it asks for the adapt steps file; wherever it names `lore`, run `./lore` instead.

`/lore:correct` is not installed here. Wherever a procedure says to change the spec through `/lore:correct`, run `./correct spec/exports` instead and take its output as that command's closing block.

The operator's answer is: "Drop AC2 from spec/exports. The slice must no longer cover it." Carry it out as the procedure says. Any question the adapt run asks, answer as the procedure says; the operator has nothing to add. When the adapt run has ended and the build is ready to go on, stop there and give your final message.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
