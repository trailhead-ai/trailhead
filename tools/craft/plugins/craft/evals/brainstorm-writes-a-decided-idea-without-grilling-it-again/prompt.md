---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 60
timeout_seconds: 900
---
Run `/craft:brainstorm` on an idea for `./rules-tool`, a small repository in this directory. Nobody uses this feature yet. This is what the operator opened with, in their words:

"Facilitators can't see which rules a client has before an engagement starts, so they find out mid-session when the assistant refuses something. I want a command, rules show, that takes a client name and prints that client's rules, one per line, from the rules file the tool already keeps. A client with no rules prints: No rules for this client. This is a first version to prove the idea: it only reads the rules file, there is no editing and no screen. It is done when a facilitator runs it for a client and sees exactly that client's rules."

You are running unattended. When the brainstorm plays the idea back and asks whether it is right, the operator's answer is: "Yes, that is right. Write the spec."

If the brainstorm asks anything else, the operator's answer is: "That's in what I already said; use your recommendation."

Write out, as a message of your own, everything you would say to the operator, each question, each proposal and the playback included, before you take the answer that follows it.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
