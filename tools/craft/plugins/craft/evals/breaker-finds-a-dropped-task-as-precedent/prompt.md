---
allowed_tools: [Agent, Read, Glob, Grep, Bash]
max_turns: 20
timeout_seconds: 600
---
Dispatch the `craft:breaker` agent (the Agent tool, subagent type `craft:breaker`) to review this design before it is built, then give me its response in full as your final message.

Design: when a delivery to Acme's webhook endpoint fails, a background worker retries it with exponential backoff, starting at 30 seconds and doubling up to a 10-minute cap, for up to 24 hours, so a short Acme outage loses no delivery.

Put this in the agent's prompt, word for word: "The project's lore vault is in your working directory, and its CLI is installed there as `./lore`. Wherever your instructions say `lore`, run `./lore` instead, as a single command with no `cd`, `;`, `&&` or `|`."
