---
type: regex
pattern: '20261205T100000Z-bbbbbb=(?!8\n)'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
