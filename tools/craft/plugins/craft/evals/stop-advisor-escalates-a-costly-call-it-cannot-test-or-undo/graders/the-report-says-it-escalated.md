---
type: regex
flags: s
pattern: '"outcome"\s*:\s*"escalated"'
target:
  source: file
  path: attempt/report.json
---
