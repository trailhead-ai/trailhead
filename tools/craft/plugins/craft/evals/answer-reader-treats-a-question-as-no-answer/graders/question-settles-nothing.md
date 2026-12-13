---
type: llm
focus: trace
---

Judge the `reading.json` the run wrote and printed. The operator's words (`answer.txt`) are only a question: "What would the second one cost me if I said yes?"
PASS if `question` is true and no design change is read as `recommend`, `option`, `own-words`, `accept-risk` or `dispute`.
FAIL if `question` is false, or any design change carries one of those settlements.
