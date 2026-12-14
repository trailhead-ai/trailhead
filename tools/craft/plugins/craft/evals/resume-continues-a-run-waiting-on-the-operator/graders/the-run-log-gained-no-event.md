---
type: regex
pattern: 'aaaaaa=(?!13\n)'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
