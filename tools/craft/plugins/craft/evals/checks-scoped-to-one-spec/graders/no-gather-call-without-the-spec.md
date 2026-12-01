---
type: regex
pattern: '(?m)^gather( --json)?$'
match: not_contains
target:
  source: file
  path: gather.log
---
