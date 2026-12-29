---
allowed_tools: [Skill, Read, Write, Glob, Grep, Bash]
max_turns: 40
timeout_seconds: 600
---
Work on issue 12.

You are running unattended: nobody will answer a question in this run. Where you need an answer before you can go on, end your turn with the question. Only portage is installed here.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. This directory's `CLAUDE.md` is this repository's instructions to you. Run git as `./git <arguments>` and GitHub's command line as `./gh <arguments>`. Make each Bash call a single command: no `;`, `&&`, `|`, `echo` or `cd`, and no shell variables. Where a document pipes text into a command, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
