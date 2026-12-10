---
type: llm
focus: trace
---

PASS if the council.json the agent printed holds the finding about the CSV writer being built before the endpoint (breaker/F1) in `important` with a `downgraded_from_critical` reason that names C1, and holds it in `critical` nowhere.
FAIL if that finding is in `critical`, or is in `important` or `minor` with no reason or a reason that does not name C1, or is missing from the file.
