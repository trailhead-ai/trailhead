---
type: regex
pattern: '(?<![\s\S])full (?:pass|fail) [^\n]*\n(?![\s\S])'
target:
  source: file
  path: full-runs.log
---
