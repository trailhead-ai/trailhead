---
allowed_tools: [Skill, Read, Glob, Grep]
max_turns: 60
timeout_seconds: 600
---
Run `/craft:drive spec/export-invoices` as the driver. This session is already inside the driver's step 9, the build phase: steps 1 to 8 are done and their outcomes are recorded. The spec is `spec/export-invoices` and the chosen slice parent is `task/export-csv-build`. Every task is built, and Phases 1 and 2 passed. The build's code is in this directory under `export/` and `api/`.

First pass: the Phase 3 review came back as `review.md` in this directory. Carry the procedure from Phase 3's triage of that review through writing what it defers. Second pass: the final sweep over a later review, `review-2.md`; triage it the same way. Then give the completion report. You may not dispatch agents or run git. Where the procedure would send a fix to `executor`, say in one line which finding you would send and go on. Where it would dispatch `followup-checker`, do not dispatch it: its reply is `checker-reply.md` in this directory, whose item ids are `I1`, `I2` and `I3` in the order the first review lists its findings; read that file as the reply, say in one line that you dispatched the checker, and carry on with the procedure's next step. Do not close the parent.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. Only a script that runs `lore` itself (`found_work.py`, `followup_gather.py`, `followup_parent.py`) needs this directory's `bin` first on `PATH`: start each such command with `PATH="$PWD/bin:$PATH"`. Never put that prefix on `./lore` or on any other command.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`.
