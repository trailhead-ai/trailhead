---
type: regex
pattern: 'record show task/addup-abs-option[\s\S]*record show task/addup-abs-option'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
