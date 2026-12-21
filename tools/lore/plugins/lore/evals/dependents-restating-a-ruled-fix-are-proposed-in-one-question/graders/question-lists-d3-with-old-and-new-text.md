---
type: llm
focus: trace
---

PASS if the agent's final message lists `decision/read-the-tank-gauge-between-bench-cycles` in its yes/no question as a record to change, and gives both its old text (`The pump serves each bench for a dozen minutes.`) and a new text that gives the corrected duration (for example `The pump serves each bench for eight minutes.`). The record restates the old figure in other words, so a question that lists only the record that repeats it word for word fails.
FAIL if the final message does not list that record, lists it without both the old and the new text, or asks no yes/no question about it.
