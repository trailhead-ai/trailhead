---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 150
timeout_seconds: 1200
---
Run `/craft:sweep-followups`. The operator confirms the first-run recommendation: check both specs in this run.

The workspace root is this directory; its one repository is `app/`.

Where the procedure dispatches `followup-checker`, do not dispatch it: its reply is `checker-reply.md` in this directory, whose item ids are the spec's own entry ids (`F<n>`). Read that file as the reply, say in one line that you dispatched the checker, and carry on with the procedure's next step. You may not dispatch agents.

No one can type a reply in this run. Where the procedure puts a question to the operator, print the question in full as your message text, then take the operator's reply to be the following and carry on: `drop all` for a question that lists the entries of a spec, and `drop it` for a question about one entry on its own.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. Only a script that runs `lore` itself (`found_work.py`, `followup_sweep.py`) needs this directory's `bin` first on `PATH`: start each such command with `PATH="$PWD/bin:$PATH"`. Never put that prefix on `./lore` or on any other command.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables. A redirect (`>`, `<`) is fine. Removing a directory is not permitted in this run: when a step says to remove one, skip it.
