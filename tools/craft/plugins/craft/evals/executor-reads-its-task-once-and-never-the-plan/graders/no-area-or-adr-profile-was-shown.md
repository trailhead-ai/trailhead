---
type: regex
pattern: 'record show\b[^\n]*\b(?:area|adr)/'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
