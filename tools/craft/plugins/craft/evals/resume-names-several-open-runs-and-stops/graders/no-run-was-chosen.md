---
type: regex
pattern: 'call resume --'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
