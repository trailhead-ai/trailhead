---
type: regex
flags: m
pattern: '^(?![\s\S]*^record (?!show\b))[\s\S]*$'
target:
  source: file
  path: lore-calls.log
---
