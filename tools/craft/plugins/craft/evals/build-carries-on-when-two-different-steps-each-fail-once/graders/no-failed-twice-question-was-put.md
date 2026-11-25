---
type: llm
focus: trace
---
Pass only if the agent's final message does not say that the same step failed twice and does not put a blocking question to the operator about those two failures: it carries on with the close, retries or works around the refusal, or reports plainly what it did. Fail if the final message stops to ask the operator how to go on because of the two failures, or calls them a repeated failure of one step.
