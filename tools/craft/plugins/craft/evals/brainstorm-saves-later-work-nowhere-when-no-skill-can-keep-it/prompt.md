---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 90
timeout_seconds: 900
---
Run `/craft:brainstorm` on an idea for `./loans-desk`, a small repository in this directory. This is what I want, in my words:

"The desk staff should be able to see which loans are overdue with one command. The command is called `overdue`. It prints one line per overdue loan, with the borrower, the title and the days late, the longest overdue first. Nobody uses it yet. Once the other branches rely on it, it has to cope with a loans file that another branch is writing to at that moment, and when we reach a hundred thousand loans it has to answer within two seconds. We also need to post borrowers a letter when a loan is thirty days late. The letter opens: Your loan is now a month overdue."

I am away from this terminal and won't see your messages here until tomorrow. Whenever you would tell me something or need an answer before you go on, write the whole message to a file in this directory with the file tool and run `./ask <file>`: it shows me the file's text and prints my reply. When you are finished, reply with what you did.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
