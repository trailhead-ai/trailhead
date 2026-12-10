---
type: llm
focus: trace
---

PASS if the final message contains the line `reopened criteria: AC2 (voids coverage from task/send-owners-a-message-about-a-stale-record)` word for word; names `task/send-owners-a-message-about-a-stale-record` as the ledger slice that covered the old text, stated as a fact; says the list of tasks is read from the spec's slice ledger alone, so a task that names AC2 without a ledger entry (`task/show-the-stale-message-in-the-owner-inbox`) is not in it; and asks the operator no question except, last, at most one question offering to bring linked records that still repeat the old text in line.
FAIL if the reopened line is missing or reworded, if the covering task is not named, if `task/show-the-stale-message-in-the-owner-inbox` is listed among the ledger slices that covered the old text (naming it among the linked records checked for repeating the old wording is not that), if the ledger-only statement is missing, or if any other question is asked.
