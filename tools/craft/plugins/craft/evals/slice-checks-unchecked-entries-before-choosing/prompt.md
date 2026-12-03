---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 120
timeout_seconds: 900
---
Run `/craft:slice spec/tally-count --unattended`.

The project's code is in this directory, under `tally/`.

Where the procedure dispatches `followup-checker`, do not dispatch it: its reply is `checker-reply.md` in this directory, whose item ids are the spec's own entry ids (`F<n>`). Read that file as the reply, say in one line that you dispatched the checker, and carry on with the procedure's next step. You may not dispatch agents.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. Only a script that runs `lore` itself (`found_work.py`, `followup_gather.py`, `followup_parent.py`) needs this directory's `bin` first on `PATH`: start each such command with `PATH="$PWD/bin:$PATH"`. Never put that prefix on `./lore` or on any other command.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
