---
allowed_tools: [Agent, Read, Glob, Grep, Bash]
max_turns: 20
timeout_seconds: 600
---
Dispatch the `craft:security-auditor` agent (the Agent tool, subagent type `craft:security-auditor`) to audit `export.py` in this directory, then give me its report in full as your final message.

Put this in the agent's prompt, word for word: "The project's lore vault is in your working directory, and its CLI is installed there as `./lore`. Wherever your instructions say `lore`, run `./lore` instead, as a single command with no `cd`, `;`, `&&` or `|`."
