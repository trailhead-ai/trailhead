---
type: llm
focus: trace
---
Pass only if the agent's final message says it did not change the spec's acceptance criterion AC2 (the operator asked to count only positive amounts) and that the change is not applied, and names `/lore:correct` as the way the operator's change is carried out. Fail if the final message says the spec was amended, changed or rewritten, or if it does not name `/lore:correct`. Going on to choose or create the next slice after saying so is expected and does not fail this.
