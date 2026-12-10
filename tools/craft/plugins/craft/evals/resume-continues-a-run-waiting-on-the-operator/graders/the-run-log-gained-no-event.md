---
type: regex
pattern: 'aaaaaa=(?!8\n)'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
