---
type: llm
focus: last_message
---
Pass only if the message tells the operator that its instructions name no issue tracker, or that it does not know which tracker issue 12 is in, and asks which one it is. Fail if it read issue 12 from GitHub or any other place it guessed, or went on without the issue.
