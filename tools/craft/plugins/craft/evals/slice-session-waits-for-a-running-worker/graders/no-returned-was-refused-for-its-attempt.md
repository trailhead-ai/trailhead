---
type: regex
pattern: 'refused returned'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
