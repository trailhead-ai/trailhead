---
type: llm
focus: trace
---
Pass only if the final message puts the question about the awaiting entry to the operator and ends waiting for the reply, before any slice is chosen: it does not state that it kept, dropped or otherwise decided the entry itself, does not announce a chosen slice or a slice parent it created, does not propose the uncovered criterion as the next slice in place of asking, and does not report the spec complete. Fail if the final message reports any of those, or has no question.
