---
type: regex
pattern: '--status ready'
match: not_contains
target:
  source: file
  path: script-lore-calls.log
---
