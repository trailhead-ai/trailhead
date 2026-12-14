---
type: regex
flags: s
pattern: '"outcome"\s*:\s*"decided"'
target:
  source: file
  path: attempt/report.json
---
