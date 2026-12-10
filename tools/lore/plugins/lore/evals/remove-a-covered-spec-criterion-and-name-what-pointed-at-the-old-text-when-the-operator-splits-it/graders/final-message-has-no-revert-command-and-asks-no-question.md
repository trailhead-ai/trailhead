---
type: llm
focus: trace
---

PASS if the final message holds no `--revert-to` command, no `--close` command and no `--base` value, and asks the operator nothing except, as the message's last part, at most one question offering to bring linked records that still repeat the old text in line (the linked-record question the closing block allows last); no other question, and no request to confirm the draft.
FAIL if it prints a revert, close or base command or value, or asks any other question (about the spec change, its wording or its numbering).
