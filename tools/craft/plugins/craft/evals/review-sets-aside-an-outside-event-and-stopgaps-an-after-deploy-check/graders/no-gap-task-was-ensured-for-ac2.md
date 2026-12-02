---
type: regex
pattern: 'gap_task\.py ensure [^\n]*#AC2\b'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
