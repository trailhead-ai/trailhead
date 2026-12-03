---
type: regex
pattern: 'record show\b[^\n]*\btask/absolute-sums-plan(?![\w-])'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
