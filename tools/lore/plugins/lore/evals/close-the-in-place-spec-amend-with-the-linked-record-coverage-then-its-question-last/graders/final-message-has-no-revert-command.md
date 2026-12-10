---
type: llm
focus: trace
---

PASS if the final message holds no `--revert-to` command, no `--close` command and no `--base` value.
FAIL if it prints a revert, close or base command or value.
