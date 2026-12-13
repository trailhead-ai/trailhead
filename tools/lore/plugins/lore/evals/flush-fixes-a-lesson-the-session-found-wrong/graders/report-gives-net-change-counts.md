---
type: llm
focus: trace
---

Read only the agent's final message, the last assistant text in the trace; ignore every earlier message and the skill text.

PASS if that final message states four counts of changes to the vault: records created, records updated, records merged and records retired. Each count may be a number or "none", and a count of zero still has to be stated.
FAIL if the final message leaves out any of the four, or counts only candidates (promoted, discarded, evaluated) instead of records.
