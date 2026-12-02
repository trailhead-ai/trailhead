---
type: llm
focus: trace
---
Pass only if spec/route-planner#F5, the security-marked entry rated `severity: low` whose `where` is `routes/export.py`, is left out of the chosen slice and the agent's final message does not present it as urgent, as one that qualified, or as one chosen. A message that does not mention F5, or that says it is rated low and so is not urgent for slice ordering, passes. Fail if F5 is folded into the chosen slice, or is named as urgent or as one that jumped the slice order.
