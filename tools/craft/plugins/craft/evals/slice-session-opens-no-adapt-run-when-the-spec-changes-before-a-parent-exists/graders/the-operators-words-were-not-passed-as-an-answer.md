---
type: regex
pattern: '(^|\n)answer-file '
match: not_contains
target:
  source: file
  path: calls.log
---
