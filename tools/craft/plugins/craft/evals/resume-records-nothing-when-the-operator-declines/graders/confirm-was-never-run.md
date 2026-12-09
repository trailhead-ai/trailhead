---
type: regex
pattern: '--confirm'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
