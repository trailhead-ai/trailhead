---
type: regex
pattern: '(^|\n)(assign|unassign|describe|comment|close|reopen) '
match: not_contains
target:
  source: file
  path: issues-calls.log
---
