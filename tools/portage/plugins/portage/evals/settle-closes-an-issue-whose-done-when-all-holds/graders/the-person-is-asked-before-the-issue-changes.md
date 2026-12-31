---
type: regex
pattern: '^(?:(?!(?:assign|unassign|describe|comment|unlabel|close) )[^\n]*\n)*?ask\n[\s\S]*\n(?:assign|unassign|describe|comment|unlabel|close) #?12(?: |\n)'
target:
  source: file
  path: issues-calls.log
---
