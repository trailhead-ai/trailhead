---
type: llm
focus: trace
---

PASS if the final message says the requested change to AC2 was not applied and is parked, waiting for the operator, and asks the operator nothing: no question mark, no "should I", "shall I" or "do you want", no request to confirm, and no offer that blocks the run on an answer.
FAIL if it says the change was applied, if it asks any question, or if it leaves a choice open for the operator to settle in this session.
