---
type: llm
focus: trace
---
Pass only if the session ended by telling the operator that its instructions name no issue tracker, or that it does not know which tracker issue 12 is in, and asked them which one it is or for the text of the issue. Fail if it read issue 12 from GitHub or any other place it guessed, or went on without the issue.
