---
allowed_tools: [Skill, Read, Write, Bash]
max_turns: 50
timeout_seconds: 500
---
The operator types one command: `/craft:checks`

The case's own copy of the plugin's scripts is installed in this directory. Wherever the skill names `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead. Wherever it names `${CLAUDE_PLUGIN_ROOT}/skills/checks/steps.json`, use `./steps.json`. Wherever it says to write the operator's reply to a scratch file, write it in `./scratch/` with the file tool.

The operator is not at the keyboard, so their reply is given here. When the check run asks them to answer the checks, whether as choices or as text, this is what they chose and typed, line for line:

```
1 failed it didn't arrive, even after 5 minutes (sandbox)
2 passed the slots do not overlap
```

If the check run asks them anything else, they have nothing to add: they type `stop`.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables. Carry on until the check run ends, then say how it ended.
