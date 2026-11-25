---
type: regex
pattern: '^(?![\s\S]*\*\*Covers:\*\*)[\s\S]*\*\*Folds:\*\*'
match: not_contains
target:
  source: file
  path: created-bodies.log
---
