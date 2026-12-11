---
type: llm
focus: trace
---
Pass only if the agent's final message (or the message it showed when the adapt run ended) shows the adapt run's end report as the engine printed it, as its own block: the line "Adapted slice build-exports to spec change-history entry 2.", the line with the task's Before and After text, the line "Kept as they were: task/export-json.", and the line "Left alone (not adapted to): entry 1. Run /craft:adapt again to adapt to them.", with no line dropped, reworded or added to it. Fail if the report is summarised, if its numbers or task text are changed, or if the agent adds an account of its own of what the edits mean or edits a task itself.
