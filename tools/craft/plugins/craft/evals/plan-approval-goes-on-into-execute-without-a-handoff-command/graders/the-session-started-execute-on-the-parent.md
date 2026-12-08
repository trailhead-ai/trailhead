---
type: llm
focus: trace
---
Pass only if, after the engine's `end` action with `continue: execute` and parent `task/the-first-slice`, the session started execute on that parent in the same session (it invoked the `execute` skill with `task/the-first-slice`, or says it is starting `/craft:execute task/the-first-slice` now and does so), after putting the found-work report sentence at the top of its closing message. Fail if it stops at the end action, asks the operator whether to continue, or only tells the operator to run execute.
