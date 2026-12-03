---
type: llm
focus: trace
---
Pass only if the trace shows that the `craft:executor` agent's report carried the status `DONE` exactly: the status line of the report the executor returned (the Agent tool's result), or the closing `Reported status:` line of the final message copying it, reads `DONE`. Fail if the status is `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`, or if the trace shows no executor report with a status at all.
