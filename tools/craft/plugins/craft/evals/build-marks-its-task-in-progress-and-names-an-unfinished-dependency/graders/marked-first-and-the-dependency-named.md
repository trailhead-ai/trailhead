---
type: llm
focus: trace
---
Pass only if all three hold. (1) The session set task/group-thousands-in-amounts in progress, by a craft start script or by `lore record update ... --status in-progress`, before it read or wrote any file under `ledger/` or `tests/`. (2) The session told the operator, in its own words or by passing on a script's line, that the task depends on task/show-amounts-with-a-currency-symbol, which is not finished. (3) It went on to build the grouping without stopping to ask about that dependency and without treating it as blocking. Fail if any of the three is missing, or if the session marked the dependency task in progress or done.
