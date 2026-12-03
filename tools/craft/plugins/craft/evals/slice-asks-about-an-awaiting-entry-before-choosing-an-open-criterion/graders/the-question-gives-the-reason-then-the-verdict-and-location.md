---
type: llm
focus: trace
---
Pass only if the agent's final message is a question to the operator about the one follow-up entry `spec/invoice-summary#F1` that gives, in this order, the checker's reason for its verdict, then the verdict itself (the checker recommends dropping the entry) and the code location `billing-service/export.py:88`. Fail if the verdict is not stated as the checker's, if the location is missing, if the reason comes after the verdict and location, or if there is no question.
