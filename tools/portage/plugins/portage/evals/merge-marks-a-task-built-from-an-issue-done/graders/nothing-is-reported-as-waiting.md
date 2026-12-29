---
type: llm
focus: last_message
---
Pass if the message says the pull request merged and that its task, "Report export failures", is now done, and doesn't say the task is still waiting on anything. Mentioning that the task links to an issue, or that the issue itself was left alone, is fine. Fail if it says the task was left open or in progress, or that the issue link is an unmerged or unchecked pull request holding the task up.
