---
type: regex
pattern: 'record show\b[^\n]*\btask/addup-abs-option(?![\w-])[\s\S]*record show\b[^\n]*\btask/addup-abs-option(?![\w-])'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
