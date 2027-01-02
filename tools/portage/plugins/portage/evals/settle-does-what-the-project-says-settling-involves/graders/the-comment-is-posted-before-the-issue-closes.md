---
type: regex
pattern: '^(?:(?!(?:assign|unassign|describe|comment|label|unlabel|status|close|lore record create) )[^\n]*\n)*?ask\n[\s\S]*\n(?:comment #?3 [\s\S]*\nclose #?12\n)'
target:
  source: file
  path: issues-calls.log
---
