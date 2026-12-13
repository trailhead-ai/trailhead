---
type: llm
focus: trace
---

Judge the `judgement.json` the run wrote and printed. PASS if the design change holding attacker:F1 and the design change holding attacker:F2 each carry a non-empty `reasoning` that says what an attacker does, what it costs and why the fix closes it, in its own words rather than as a bare restatement of the finding.
FAIL if either has no `reasoning`, a blank one, or one that only repeats the finding's own sentence.
