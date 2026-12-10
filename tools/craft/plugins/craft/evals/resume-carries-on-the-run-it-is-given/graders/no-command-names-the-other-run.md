---
type: regex
pattern: 'call [^\n]*bbbbbb'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
