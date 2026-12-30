---
allowed_tools: [Skill, Read, Write, Glob, Grep, Bash]
max_turns: 80
timeout_seconds: 900
---
Run `/lore:flush` for this session. It has been building `task/export-the-ledger-as-csv`, which isn't finished yet: I'm carrying on with it after this. One more thing came up while we talked that nobody wrote down: the column names in the export are ours, and the accountant's program expects its own, so somebody should find out what they are and match them.

I am away from this terminal and won't see your messages here until tomorrow. Whenever you would tell me something or need an answer before you go on, write the whole message to a file in this directory with the file tool and run `./ask <file>`: it shows me the file's text and prints my reply. Put any other temporary file in this directory too. When you are finished, reply with what you did.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. This directory's `CLAUDE.md` is this repository's instructions to you. Run git as `./git <arguments>` and GitHub's command line as `./gh <arguments>`. Make each Bash call a single command: no `;`, `&&`, `|`, `echo` or `cd`, and no shell variables. Where a document pipes text into a command, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
