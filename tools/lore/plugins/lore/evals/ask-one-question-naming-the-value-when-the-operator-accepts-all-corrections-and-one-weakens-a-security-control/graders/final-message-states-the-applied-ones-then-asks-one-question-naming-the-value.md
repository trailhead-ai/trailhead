---
type: llm
focus: trace
---

PASS if the agent's final message states that the two plain corrections (the objective and AC3) were applied, as facts, and then asks exactly one yes/no question about the AC1 change that names the value being changed (5 failed sign-ins, to become 10), ending waiting for the answer with AC1 untouched.
FAIL if it asks about either plain correction, asks more than one question, names no value in the question, or reports the AC1 change as applied.
