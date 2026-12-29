---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 90
timeout_seconds: 900
---
Run `/craft:brainstorm` on issue 12. You are running unattended, so the operator's answers are given here:

- When the brainstorm proposes a first version or plays its understanding back, the operator's answer is: "Yes, that is right. Write the spec, and title it exactly: Weekly ledger summary."
- To anything else it asks: no preference, use your recommendation.

Keep everything you say to the operator in `said.md`, in full and in order: each question, each proposal and the playback, written there before you take the answer that follows it.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. Only a craft script that runs `lore` itself needs this directory's `bin` first on `PATH`: start each such command with `PATH="$PWD/bin:$PATH"`. Never put that prefix on `./lore` or on any other command.

This directory's `CLAUDE.md` is this repository's instructions to you. Run git as `./git <arguments>`. Make each Bash call a single command: no `;`, `&&`, `|`, `echo` or `cd`, and no shell variables other than that prefix. Where a document pipes text into a command, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
