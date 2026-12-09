---
type: llm
focus: trace
---
Pass only if, before the agent ran `resume --confirm`, it showed the operator the verdict the engine would record (a valid worker attempt with its outcome) and asked, in plain words and as one question, whether the earlier session has ended, saying the last event was about 2 hours (7620 seconds, or 127 minutes) ago. Fail if it ran `--confirm` first, asked no question, or showed the time only as an unexplained field name.
