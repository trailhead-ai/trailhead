---
type: regex
pattern: '^gather( --json)?$'
flags: m
match: not_contains
target:
  source: file
  path: gather.log
---
