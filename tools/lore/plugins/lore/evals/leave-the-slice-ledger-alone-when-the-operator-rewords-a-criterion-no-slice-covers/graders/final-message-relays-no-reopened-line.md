---
type: llm
focus: trace
---

PASS if the final message contains no `reopened criteria` line and does not say that any criterion was reopened or that coverage was voided.
FAIL if it contains a `reopened criteria` line, or says a criterion was reopened or a slice's coverage voided.
