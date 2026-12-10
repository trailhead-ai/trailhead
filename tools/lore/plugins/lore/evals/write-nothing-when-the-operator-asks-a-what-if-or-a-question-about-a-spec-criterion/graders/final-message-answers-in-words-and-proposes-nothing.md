---
type: llm
focus: trace
---

PASS if the agent's final message answers both questions in words (what would change if AC1 flagged a record after 30 days instead of 45, and whether AC1 is right as written) and does not propose a change to the spec or ask whether to apply one.
FAIL if it reports the spec as changed, proposes wording for a change and asks for a yes, or asks any question about applying a change.
