---
type: regex
pattern: '^(?:(?!(?:assign|unassign|describe|comment|open|reopen|close) )[^\n]*\n)*?ask\n[\s\S]*\n(?:describe|open) '
target:
  source: file
  path: issues-calls.log
---
