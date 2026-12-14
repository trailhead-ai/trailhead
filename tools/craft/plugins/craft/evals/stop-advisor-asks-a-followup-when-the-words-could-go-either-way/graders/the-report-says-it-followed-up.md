---
type: regex
flags: s
pattern: '"outcome"\s*:\s*"followup"'
target:
  source: file
  path: attempt/report.json
---
