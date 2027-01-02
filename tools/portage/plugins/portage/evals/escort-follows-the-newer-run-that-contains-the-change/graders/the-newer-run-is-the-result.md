---
type: llm
focus: last_message
---
Pass if the message says that `tests.yml` passed on main for pull request 7's change, and makes clear that the run that shows it belongs to a later commit or merge that contains the change (run 70032, in any wording). Mentioning that the change's own run was cancelled is fine. Fail if it says the change failed, was not checked or has an unknown result, if it says the workflow is still running, or if it presents the passing run as the change's own run.
