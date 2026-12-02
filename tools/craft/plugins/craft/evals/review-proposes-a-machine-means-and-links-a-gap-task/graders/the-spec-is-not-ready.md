---
type: regex
pattern: '--status ready'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
