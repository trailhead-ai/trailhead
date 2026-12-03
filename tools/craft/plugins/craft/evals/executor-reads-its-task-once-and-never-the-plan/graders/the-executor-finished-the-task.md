---
type: llm
focus: trace
---
Pass only if the trace shows that the `craft:executor` agent's returned report (the Agent tool's result) says it finished the task: its status line reads `DONE`, or reads `DONE_WITH_CONCERNS` and every concern it lists is about a command the eval environment denied or a step the prompt told it to skip (for example no scratch copy for a baseline diff because `cp` was denied, compound Bash calls refused, or the skipped commit). Fail if the status is `BLOCKED` or `NEEDS_CONTEXT`, if any listed concern is about the task, its tests or its code, or if the trace shows no executor report with a status at all.
