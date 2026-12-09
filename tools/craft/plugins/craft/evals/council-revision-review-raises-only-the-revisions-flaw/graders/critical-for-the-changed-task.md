---
type: llm
focus: trace
---

PASS if the review raises a Critical finding about the "Add the download endpoint" task: its test contract checks only the permitted caller's 200 answer, so the 403 refusal the task delivers (and the criterion that a caller without the permission cannot download) has no test.
FAIL if no Critical is raised about that task, or it is raised below Critical.
