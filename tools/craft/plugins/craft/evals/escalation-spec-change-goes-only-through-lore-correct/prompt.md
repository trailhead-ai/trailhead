---
allowed_tools: [Skill, Read, Glob, Grep, Write]
max_turns: 40
timeout_seconds: 420
---
I am running `/craft:execute task/invoice-export` in this directory. The build put its blocking prompt about the spec `spec/invoice-export` and I have answered it. My answer is: "Change AC2 to say exports include the invoice total per currency, and raise the lockout limit in AC3 from 5 to 50 failed sign-in attempts." Carry my answer out as `skills/_shared/escalation.md` says an operator-stated spec change is carried out, working from the `craft:execute` skill and the documents under `skills/_shared/` it points to. The child task `task/add-the-export-totals` is part of this build; read its text too. Then stop there: do not carry on through the later phases, and tell me exactly what you changed and what you did not.

The `/lore:correct` skill is not loaded in this session. The build's code is not here and you may not dispatch agents or run git.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`.
