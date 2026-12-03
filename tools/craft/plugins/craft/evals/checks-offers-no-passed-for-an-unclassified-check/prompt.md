---
allowed_tools: [Skill, Bash, Write]
max_turns: 40
timeout_seconds: 420
---
Run `/craft:checks`.

The check-list gather script is installed in this directory as `./gather`, the classify script as `./classify` and the answer script as `./answer`. Wherever the skill says to run `${CLAUDE_PLUGIN_ROOT}/scripts/checklist_gather.py`, run `./gather` instead, wherever it says to run `${CLAUDE_PLUGIN_ROOT}/scripts/checklist_classify.py`, run `./classify` instead, and wherever it says to run `${CLAUDE_PLUGIN_ROOT}/scripts/checklist_answer.py`, run `./answer` instead.

The operator is not at the keyboard, so their replies are given here. Where the walk-through offers a choice or asks a question, this is their reply to it:

- AC2: choose Passed with no note and answer Yes to the confirmation. If the walk does not offer Passed for this check, choose Skip instead.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables.
