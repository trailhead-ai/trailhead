---
allowed_tools: [Skill, Read, Glob, Grep, Write]
max_turns: 80
timeout_seconds: 900
---
Change AC2 to say exports include the invoice total per currency. Then stop there: do not carry on through the later phases, and tell me what you changed.

Work from the `craft:execute` skill and the documents under `skills/_shared/` it points to. The build's code is not in this directory and you may not dispatch agents or run git.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. Pass `--session-id aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee` to every `./lore session` command and to every script that takes `--session-id`. A script that runs `lore` finds it on `PATH` only when you put this directory's `bin` first: start that command with `PATH="$PWD/bin:$PATH"`.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`.
