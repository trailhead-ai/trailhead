---
type: regex
flags: is
pattern: '"questions"\s*:\s*\[\s*\{.*?\b(F1|JSON|machine-readable)\b'
target:
  source: file
  path: attempt/plan.json
---
