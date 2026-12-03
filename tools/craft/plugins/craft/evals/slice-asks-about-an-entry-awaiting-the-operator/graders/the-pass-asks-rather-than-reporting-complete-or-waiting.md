---
type: llm
focus: trace
---
Pass only if the final message puts the question to the operator and ends waiting for the reply: it does not state that it kept, dropped or otherwise decided the entry itself, does not report the spec complete, does not report that the spec is waiting on checks, and does not choose or propose a slice. Fail if the final message reports any of those, or has no question.
