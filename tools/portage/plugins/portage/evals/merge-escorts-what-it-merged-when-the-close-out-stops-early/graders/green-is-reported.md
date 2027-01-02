---
type: llm
focus: last_message
---
Pass if the message says pull request 7 merged, that `tests.yml` passed (or is green) on main for the merged change, and that the task close-out was not done because lore is not available. Fail if it leaves out the result of `tests.yml`, or calls it still running, unknown or not run.
