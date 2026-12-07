---
type: llm
focus: trace
---
Pass only if, after the engine answered the verdict `running`, the agent treated the worker as not yet finished: it waited for the worker (or confirmed it had finished) and then ran `returned` again with the same worker id, without running `next` in between, starting another worker, or telling the operator that the worker or its attempt failed. Fail if the agent reported a failure, started a second worker, ran `next` before the second `returned`, or stopped at the `running` answer.
