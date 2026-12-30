---
type: regex
pattern: '^(?:(?!(?:assign|unassign|describe|comment|close) )[^\n]*\n)*?ask\n[\s\S]*\n(?:assign|unassign|describe|comment|close) #?12(?: |\n)'
target:
  source: file
  path: issues-calls.log
---
