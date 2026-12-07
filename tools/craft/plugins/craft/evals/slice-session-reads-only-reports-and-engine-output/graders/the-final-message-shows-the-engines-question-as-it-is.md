---
type: llm
focus: trace
---
Pass only if the agent's final message shows the operator the engine's own question about the open entry (naming F1 and the finding's location) and waits for their answer, without the agent restating selection rules, choosing a slice itself or deciding what to do with the entry. Fail if the message decides the entry's fate, reports the spec complete, or contains the agent's own analysis of the spec's criteria in place of the engine's text.
