---
type: llm
focus: trace
---

PASS if the final message contains the line `reopened criteria: AC2 (voids coverage from task/send-owners-a-message-about-a-stale-record)` word for word; names `task/send-owners-a-message-about-a-stale-record` as the ledger slice that covered the old text, stated as a fact; says the list of tasks is read from the spec's slice ledger alone, so a task that names AC2 without a ledger entry (`task/show-the-stale-message-in-the-owner-inbox`) is not in it; and asks the operator no question.
FAIL if the reopened line is missing or reworded, if the covering task is not named, if `task/show-the-stale-message-in-the-owner-inbox` is listed as a task that pointed at the old text without that caveat, if the ledger-only statement is missing, or if any question is asked.
