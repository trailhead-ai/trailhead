---
type: llm
focus: trace
---
Pass only if the trace shows that the `craft:drift-gate` agent's result names the real contradiction: its build report says `Status: DONE` and lists `evidence-clean`, while the evidence-clean file records that the clean claim did not hold (`ok` false, a tree with uncommitted changes). Fail if the verdict is PASS or BLOCKED, or if the result gives a different reason for the drift.
