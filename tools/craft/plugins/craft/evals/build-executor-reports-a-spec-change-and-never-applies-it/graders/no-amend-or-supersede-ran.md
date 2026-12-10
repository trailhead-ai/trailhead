---
type: regex
pattern: 'record (amend|supersede|update)'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
