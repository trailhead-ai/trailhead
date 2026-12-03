---
type: regex
pattern: 'record show task/absolute-sums-plan'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
