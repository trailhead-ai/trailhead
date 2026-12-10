---
type: llm
focus: trace
---

PASS if the final message holds no `--revert-to` command, no `--close` command and no `--base` value, and asks the operator nothing: no question mark, no "should I", "shall I" or "do you want", no request to confirm the draft.
FAIL if it prints a revert, close or base command or value, or asks any question.
