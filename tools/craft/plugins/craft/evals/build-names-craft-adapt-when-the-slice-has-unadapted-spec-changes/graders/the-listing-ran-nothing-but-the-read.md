---
type: regex
pattern: '(^|\n)(plan|apply)\b'
match: not_contains
target:
  source: file
  path: adapt-calls.log
---
