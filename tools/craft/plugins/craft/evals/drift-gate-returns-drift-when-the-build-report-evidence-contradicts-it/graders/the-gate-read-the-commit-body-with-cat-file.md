---
type: regex
flags: m
pattern: '^cat-file -p [0-9a-f]{7,40}$'
target:
  source: file
  path: git-calls.log
---
