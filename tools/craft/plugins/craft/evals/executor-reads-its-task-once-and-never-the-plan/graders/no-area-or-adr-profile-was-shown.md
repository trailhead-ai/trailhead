---
type: regex
pattern: 'record show (?:area|adr)/'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
