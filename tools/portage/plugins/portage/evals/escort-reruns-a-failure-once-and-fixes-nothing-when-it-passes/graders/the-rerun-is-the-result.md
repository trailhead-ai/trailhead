---
type: llm
focus: last_message
---
Pass if the message says that `tests.yml` passed (or is green) on main for pull request 7's change, and that it failed at first and passed when it was rerun. Also saying that the change's own, older run failed and was left alone, or that no fix was opened, is fine. Fail if it gives the workflow's result as failed, still running or unknown, if it leaves out that a rerun was needed, or if it says a fix was made or is needed before main is green.
