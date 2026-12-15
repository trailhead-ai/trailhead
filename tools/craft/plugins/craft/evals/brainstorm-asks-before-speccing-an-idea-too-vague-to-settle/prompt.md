---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 40
timeout_seconds: 480
---
Run `/craft:brainstorm` on an idea for `./rules-tool`, a small repository in this directory. This is everything the operator said, in their words:

"Facilitators keep having a rough time with the assistant during engagements. I want to make that better somehow."

The operator has stepped away. When the brainstorm would wait for the operator's answer, end the run there, with that message as your last.

Write out, as a message of your own, everything you would say to the operator, each question, each proposal and the playback included, before you take the answer that follows it.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
