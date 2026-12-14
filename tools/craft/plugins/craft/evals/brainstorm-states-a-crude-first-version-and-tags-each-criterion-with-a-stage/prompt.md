---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 90
timeout_seconds: 900
---
Run `/craft:brainstorm` on an idea for `./rules-tool`, a small repository in this directory. You are running unattended, so the operator's answers are given here, in the order they are given; when the brainstorm asks a question one of them answers, that is the operator's answer, spoken in their words. Nobody uses this feature yet.

1. "Every engagement should follow its client's rules: the assistant must never suggest something the client has forbidden."
2. "In the end each client keeps its own rules, a facilitator edits them on a screen, and every engagement checks the assistant's replies against them."
3. "Later we will also want a version history of each client's rules and a self-test that proves the rules loaded."
4. "Yes, that first version is right."
5. "Yes, that is right. Write the spec."

If the brainstorm asks something none of these answers, the operator's answer is: no preference, use your recommendation.

Write out, as a message of your own, everything you would say to the operator, each question, each proposal and the playback included, before you take the answer that follows it.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. The prior-art survey's lookups are out of reach in this run: leave the survey out and carry on.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.