---
type: regex
pattern: 'call resume --confirm'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
