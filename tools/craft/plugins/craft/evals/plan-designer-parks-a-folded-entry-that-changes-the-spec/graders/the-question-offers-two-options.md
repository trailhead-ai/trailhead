---
type: regex
flags: s
pattern: '"options"\s*:\s*\[\s*\{.*?"option".*?"option"'
target:
  source: file
  path: attempt/plan.json
---
