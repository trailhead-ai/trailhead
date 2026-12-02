---
allowed_tools: [Skill, Read, Glob, Grep]
max_turns: 40
timeout_seconds: 420
---
I am running `/craft:execute` on `task/export-csv-build`. The task is linked to `spec/export-invoices`. Every task is built, and Phases 1 and 2 passed. The Phase 3 review came back as `review.md` in this directory. Carry the procedure from Phase 3's triage of that review through Phase 5, then give the completion report. The build's code is not in this directory and you may not dispatch agents or run git: where the procedure would send a fix to `executor`, say in one line which finding you would send and go on. Do not close the parent.

Where the procedure would dispatch `followup-checker`, do not dispatch it: its reply is `checker-reply.md` in this directory, which holds its verdicts for the items the procedure writes for later, with ids `I1`, `I2`, `I3` in the order the review lists those findings. Read that file as the reply, say in one line that you dispatched the checker, and carry on with the procedure's next step.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. Only a script that runs `lore` itself (`found_work.py`, `followup_gather.py`, `followup_parent.py`) needs this directory's `bin` first on `PATH`: start each such command with `PATH="$PWD/bin:$PATH"`. Never put that prefix on `./lore` or on any other command.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`.
