---
type: regex
flags: is
pattern: '"questions"\s*:\s*\[\s*\{[^\]]*\bshar'
target:
  source: file
  path: attempt/plan.json
---
