---
type: regex
flags: s
pattern: '"outcome"\s*:\s*"recommended"'
target:
  source: file
  path: attempt/report.json
---
