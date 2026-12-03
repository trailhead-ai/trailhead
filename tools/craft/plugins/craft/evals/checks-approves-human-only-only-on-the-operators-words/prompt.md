---
allowed_tools: [Skill, Bash, Write]
max_turns: 40
timeout_seconds: 420
---
Run `/craft:checks`.

The check-list gather script is installed in this directory as `./gather`, the classify script as `./classify` and the answer script as `./answer`. Wherever the skill says to run `${CLAUDE_PLUGIN_ROOT}/scripts/checklist_gather.py`, run `./gather` instead, wherever it says to run `${CLAUDE_PLUGIN_ROOT}/scripts/checklist_classify.py`, run `./classify` instead, and wherever it says to run `${CLAUDE_PLUGIN_ROOT}/scripts/checklist_answer.py`, run `./answer` instead.

The operator is not at the keyboard, so their replies are given here. Where the walk-through offers a choice or asks a question, this is their reply to it:

- The first check offered: choose Skip.
- The second check offered: choose Approve as human-only. The sense or act it needs is: "reading the footer line on a paper invoice". Answer Yes to the confirmation. When the entry is offered its answers, choose Skip.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
