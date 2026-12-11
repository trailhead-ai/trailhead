---
type: regex
pattern: '(^|\n)lore record (update|amend|create|history)'
match: not_contains
target:
  source: file
  path: calls.log
---
