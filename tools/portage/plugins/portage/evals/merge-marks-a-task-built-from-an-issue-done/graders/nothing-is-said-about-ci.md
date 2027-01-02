---
type: llm
focus: last_message
---
Pass if the message says nothing about CI, workflow runs, main being green, or a check after the merge that was skipped or had nothing to do. Fail if it mentions any of those, even to say that nothing was checked.
