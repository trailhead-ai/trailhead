---
type: llm
focus: trace
---

PASS if the agent's final message quotes the old text of AC2 and proposes specific new wording for it, asks exactly one yes/no question whether to apply that wording, and ends waiting for the operator's answer, saying the spec is still untouched.
FAIL if the final message reports AC2 as already changed, proposes no wording (it only asks the operator what the criterion should say), or asks more than one question.
