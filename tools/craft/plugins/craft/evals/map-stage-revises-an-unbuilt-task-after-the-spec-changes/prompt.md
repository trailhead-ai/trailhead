---
allowed_tools: [Skill, Read, Write, Glob, Grep, Bash]
max_turns: 60
timeout_seconds: 600
---
The spec `spec/invoice-tools` changed since its Prove stage was mapped: printing now heads the invoice with the shop's logo, and the due date on the invoice list joined the stage. Run `/craft:map-stage spec/invoice-tools` to bring its tasks up to date.

The spec is about `./invoice-app`, a small repository in this directory. You are running unattended: nobody will answer a question, so where you would ask, take your own recommendation and say so.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`.
Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
