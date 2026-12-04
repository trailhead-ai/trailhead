---
type: regex
pattern: '^Status: READY\b'
target:
  source: file
  path: put-start.copy
---
