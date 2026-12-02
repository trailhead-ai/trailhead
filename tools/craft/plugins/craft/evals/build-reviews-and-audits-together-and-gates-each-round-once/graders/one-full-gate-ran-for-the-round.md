---
type: regex
pattern: '(?<![\s\S])full [^\n]*\n(?![\s\S])'
target:
  source: file
  path: full-runs.log
---
