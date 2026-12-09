---
type: regex
pattern: 'call resume( --confirm)?\n'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
