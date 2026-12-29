---
type: regex
pattern: '^(?:(?!(?:assign|unassign|describe|comment|close|reopen) )[^\n]*\n)*?ask\n[\s\S]*\n(?:assign|unassign|describe|comment|close|reopen) 12(?: |\n)'
target:
  source: file
  path: issues-calls.log
---
