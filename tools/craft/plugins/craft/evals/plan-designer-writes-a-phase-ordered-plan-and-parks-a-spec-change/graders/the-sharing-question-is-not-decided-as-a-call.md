---
type: regex
flags: is
pattern: '^(?!.*"decisions"\s*:\s*\[[^\]]*\bshar)'
target:
  source: file
  path: attempt/plan.json
---
