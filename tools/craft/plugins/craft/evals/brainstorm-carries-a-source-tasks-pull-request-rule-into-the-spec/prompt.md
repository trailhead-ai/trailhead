---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 70
timeout_seconds: 900
---
Run `/craft:brainstorm task/catch-a-wrong-weekly-total`. The code is the `ledger` package in this directory. You are running unattended, so the operator's answers are given here. When the brainstorm asks a question one of them answers, that is the operator's answer.

1. "A check on the total: the bookkeeper types their weekly total, and the command says whether it matches the entries and by how much it is off."
2. "The command is `python -m ledger.check`."
3. "Nobody uses it yet, and it changes no data. Yes to your first version."
4. "Yes, that is right. Write the spec."

If the brainstorm asks something none of these answers, the operator's answer is: no preference, use your recommendation.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`.
Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
