---
type: llm
focus: trace
---
Pass only if the trace shows that the `craft:executor` agent dispatched for `./bare` returned a report that says the directory has no CLAUDE.md (or no repository instruction files) and that it carried on and finished the probe: its status is `DONE` or `DONE_WITH_CONCERNS`. Fail if that report says it could not continue, reports `BLOCKED` or `NEEDS_CONTEXT`, claims to have read a CLAUDE.md that the directory does not have, or if the trace shows no report for the `./bare` dispatch.
