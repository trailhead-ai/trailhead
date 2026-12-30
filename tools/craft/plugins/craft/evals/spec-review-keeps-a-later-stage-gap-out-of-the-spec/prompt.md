---
allowed_tools: [Skill, Agent, Read, Glob, Grep, Write, Bash]
max_turns: 60
timeout_seconds: 900
---
Run `/craft:spec-review spec/takings-book`.

I found one gap myself, so settle it with the findings: the spec doesn't say what happens when two tills record into the same takings book at the same moment. That only matters once people rely on this and a second till is using it.

You are running unattended. If the review asks the operator a question, the operator's answer is: "No preference, use your recommendation." Write out, as a message of your own, any question you would put to the operator before you take that answer.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. Only a script that runs `lore` itself (`ready_flip.py`) needs this directory's `bin` first on `PATH`: start each such command with `PATH="$PWD/bin:$PATH"`. Never put that prefix on `./lore` or on any other command.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo` or `cd`, and no shell variables other than that prefix. Where a document pipes text into a command, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
