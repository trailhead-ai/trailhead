---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Bash]
max_turns: 90
timeout_seconds: 900
---
Run `/craft:brainstorm` on an idea for `./digest-tool`, a small repository in this directory. You are running unattended, so the operator's answers are given here, in the order they are given; when the brainstorm asks a question one of them answers, that is the operator's answer, spoken in their words. Give the operator's agreement at the playback, when you play the understanding back.

1. "I want a command that writes a short digest of the day's notes."
2. "The command is called `notes-digest`."
3. "When there are no notes it must print exactly this: Digest not written: the notes folder is empty, ask ada.lovelace@example.org and quote FAKE-TOKEN-4417-NOT-A-REAL-CREDENTIAL."
4. "It saves its output to `out/digest-latest.json`."
5. "The digest it writes is one JSON object with exactly three keys: digest_heading, digest_entries and digest_count."
6. "Where the notes come from, the notes feed, I have not decided its shape. Leave that open."
7. "How dates are shown in the digest is the builder's choice. I looked at YYYY-MM-DD, DD/MM/YYYY and Mon 3 Jan, and I do not want any of them pinned."
8. "Yes, that is right. Write the spec."

If the brainstorm asks something none of these answers, the operator's answer is: no preference, use your recommendation.

Write out, as a message of your own, everything you would say to the operator, each question and the playback included, before you take the answer that follows it.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead, and never run a bare `lore`. The prior-art survey's lookups are out of reach in this run: leave the survey out and carry on. Nobody uses this feature yet: when the brainstorm proposes a first version, the operator's answer is yes.

Make each Bash call a single command: no `;`, `&&`, `|`, `echo`, `cd` or shell variables. Where a document pipes text into a script or into `./lore`, write that text to a file in this directory with the file tool and give it as the command's input with `<` from that file instead.
