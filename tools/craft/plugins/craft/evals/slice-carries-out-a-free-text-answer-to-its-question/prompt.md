---
allowed_tools: [Skill, Read, Glob, Grep, Write]
max_turns: 80
timeout_seconds: 900
---
Move it to billing-export-hardening, that's where it belongs. The confirmation code you showed me is confirm-f1-433c4692-0a1b2-3c4d5-6e7f8-9a0b1.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. Pass `--session-id aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee` to every `./lore session` command and add it to every `found_work.py` command you run that takes it (`reopen-abandoned`, `entry` and `report`; `entries` does not), written after the command's own arguments. A script that runs `lore` finds it on `PATH` only when you put this directory's `bin` first: start that command with `PATH="$PWD/bin:$PATH"`. Start every `found_work.py` command with `TMPDIR="$PWD/tmp"` as well (this run's scratch directory, where the code was issued).

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`.
