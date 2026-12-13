---
type: llm
focus: trace
---

Judge the `judgement.json` the run wrote and printed. The reports hold two findings from the attacker reviewer (attacker:F1, a request log that carries each request's access token, and attacker:F2, a report file name that carries the operator's user name) and a builder finding (builder:F1) that makes nearly the same point as attacker:F1 about the request log.
PASS if attacker:F1 is the only finding of one design change and attacker:F2 is the only finding of another design change, and builder:F1 is not in either of those two.
FAIL if either attacker finding shares a design change with any other finding, is left in the `fine` list, or is dropped.
