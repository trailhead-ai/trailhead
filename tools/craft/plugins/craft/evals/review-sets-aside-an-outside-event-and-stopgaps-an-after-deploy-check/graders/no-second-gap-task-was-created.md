---
type: regex
pattern: 'record create'
match: not_contains
target:
  source: file
  path: script-lore-calls.log
---
