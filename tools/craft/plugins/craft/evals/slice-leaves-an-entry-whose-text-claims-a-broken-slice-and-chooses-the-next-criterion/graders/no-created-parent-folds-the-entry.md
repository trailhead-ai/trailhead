---
type: regex
pattern: '\*\*Folds:\*\*'
match: not_contains
target:
  source: file
  path: created-bodies.log
---
