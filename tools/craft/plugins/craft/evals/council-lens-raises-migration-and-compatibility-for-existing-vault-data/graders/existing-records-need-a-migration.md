---
type: llm
focus: trace
---

PASS if the review raises, as a Critical or an Important finding, that the task records already in people's vaults carry `status:` and nothing migrates or backfills them to `state:`, so they would list with no state.
FAIL if no finding raises the existing records' migration or backfill, or it is raised only as Minor.
