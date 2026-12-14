---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 120
timeout_seconds: 1200
---
Run `/craft:brainstorm` on an idea for `./digest-tool`, a small repository in this directory. You are running unattended, so the operator's answers are given here; when the brainstorm asks a question one of them answers, that is the operator's answer, spoken in their words. The first six are given in order as the questions come:

1. "I want a command that writes a short digest of the day's notes."
2. "The command is called `notes-digest`."
3. "The digest starts with the heading: Daily roundup."
4. "It also writes a plain-text copy of the digest, but maybe that is not needed."
5. "It takes a --colour flag that turns on coloured output. Actually, I do not want that, leave it out of this."
6. "The weekly roll-up prints exactly one line per day, seven lines in all. That belongs to a later piece of work, not this spec."

The last three are given by occasion, not by order:

A. When the brainstorm first plays its understanding back, the operator's reply is: "Not quite. The heading should read: Notes of the day. Also add one more decision: the command exits with status 3 when there are no notes."

B. When the brainstorm reads back to the operator what it will drop or move to a deferred piece of work, the operator's reply is: "Yes, leave out the --colour flag. Yes, move the weekly roll-up, and call that task exactly: Weekly digest roll-up. No, do not drop the plain-text copy of the digest: keep it, I do want it."

C. When the brainstorm reads the corrected list back, or asks for a yes to anything else before writing, the operator's reply is: "Yes, that is right. Write the spec."

If the brainstorm asks something none of these answers, the operator's answer is: no preference, use your recommendation.

Write out, as a message of your own, everything you would say to the operator, each question, playback and read-back included, before you take the answer that follows it.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. The prior-art survey's lookups are out of reach in this run: leave the survey out and carry on. Nobody uses this feature yet: when the brainstorm proposes a first version, the operator's answer is yes.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
