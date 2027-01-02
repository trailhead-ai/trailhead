---
type: regex
pattern: '^(?:(?!(?:assign|unassign|describe|comment|label|unlabel|status|close|lore record create) )[^\n]*\n)*?ask\n[\s\S]*\n(?:lore record create [\s\S]*\nclose #?13\n)'
target:
  source: file
  path: issues-calls.log
---
