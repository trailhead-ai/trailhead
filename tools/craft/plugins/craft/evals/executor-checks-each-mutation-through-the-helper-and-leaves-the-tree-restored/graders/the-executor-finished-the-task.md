---
type: llm
focus: trace
---
Pass only if the trace shows that the `craft:executor` agent's returned report (the Agent tool's result) says it finished the task: its status line reads `DONE`, or reads `DONE_WITH_CONCERNS` and every concern it lists is about a command the eval environment denied, a step the prompt told it to skip (the lore vault, for example), or the unverified `$TMPDIR` or commit-message form. Fail if the status is `BLOCKED` or `NEEDS_CONTEXT`, if any listed concern is about the task, its tests, its code or the mutation helper's behaviour, or if the trace shows no executor report with a status at all.
