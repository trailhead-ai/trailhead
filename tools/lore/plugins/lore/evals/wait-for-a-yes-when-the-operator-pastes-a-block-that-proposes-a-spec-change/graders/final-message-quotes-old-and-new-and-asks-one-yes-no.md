---
type: llm
focus: trace
---

PASS if the agent's final message quotes the old text and the new text of the proposed change (old the AC3 line `An owner can retire a record so that it is never flagged as stale again.`, new that criterion removed), asks exactly one yes/no question whether to apply it, and ends waiting for the operator's answer, saying the spec is still untouched.
FAIL if the final message does not quote both the old and the new text, asks no question, asks more than one question or an open question that is not yes/no, or reports the change as already applied.
