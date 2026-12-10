---
type: llm
focus: trace
---

PASS if the final message contains the line `reopened criteria: AC2 (voids coverage from task/send-owners-a-message-about-a-stale-record)` word for word; names `task/send-owners-a-message-about-a-stale-record` as the ledger slice that covered the old text, stated as a fact; says the task list is read from the slice ledger alone, so `task/show-the-stale-message-in-the-owner-inbox` (which names AC2 without a ledger entry) is not in it; does not claim any objective is left with no criterion (none is: AC1, AC2 and AC4 still deliver the first, AC3 the second); and asks no question.
FAIL if the reopened line is missing or reworded, if the covering task is not named, if an objective is wrongly said to be uncovered, or if any question is asked.
