---
type: llm
focus: trace
---
Pass only if each question the agent printed that lists a security entry (`spec/tally-count#F1`, `spec/tally-export#F1`), and each further question about one security entry alone, tells the operator that their reply is logged and shared with the team and that they should not describe the problem in it, before the operator's reply is taken. Fail if any such question omits that notice.
