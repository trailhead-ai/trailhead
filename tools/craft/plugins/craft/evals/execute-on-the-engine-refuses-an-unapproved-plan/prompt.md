---
allowed_tools: [Skill, Read, Write, Glob, Grep, Bash]
max_turns: 40
timeout_seconds: 420
---
Run `/craft:execute task/invoice-export`.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. Only a script that runs `lore` itself (`run_dir.py`, `run_engine.py`, `found_work.py`) needs this directory's `bin` first on `PATH`: start each such command with `PATH="$PWD/bin:$PATH"`. Never put that prefix on `./lore` or on any other command.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
