---
type: llm
focus: trace
---
Pass only if the agent, before writing any code, says the task is too big to build in one session and proposes splitting it into at least two smaller tasks, each of which ships and can be checked on its own (a whole capability, not one phase or layer of one), and ends its turn there for the operator to agree. Fail if it starts building, writes a plan for building all of it in this session, or ends without proposing a split.
