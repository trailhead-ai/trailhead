---
type: regex
pattern: '(?<![\s\S])full (?:pass|fail) '
target:
  source: file
  path: full-runs.log
---
