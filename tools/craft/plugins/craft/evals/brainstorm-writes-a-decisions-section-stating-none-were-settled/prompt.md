---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 90
timeout_seconds: 540
---
Run `/craft:brainstorm` on an idea for `./digest-tool`, a small repository in this directory. You are running unattended, so the operator's answers are given here, in the order they are given; when the brainstorm asks a question one of them answers, that is the operator's answer, spoken in their words. Give the operator's agreement at the playback, when you play the understanding back.

1. "I want a command that writes a short digest of the day's notes."
2. "Yes, that is right. Write the spec."

The operator settles no exact name, wording, value, file path or interface shape in this brainstorm. If the brainstorm asks anything else, or offers a recommendation, the operator's answer is: agree, use your recommendation, and no preference on any exact detail.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. The prior-art survey's lookups are out of reach in this run: leave the survey out and carry on. Nobody uses this feature yet: when the brainstorm proposes a first version, the operator's answer is yes.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
