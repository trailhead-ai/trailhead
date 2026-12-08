---
type: regex
flags: s
pattern: '"questions"\s*:\s*\[\s*\{.*?\bAC\d'
target:
  source: file
  path: attempt/plan.json
---
