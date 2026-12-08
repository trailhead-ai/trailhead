---
type: regex
flags: is
pattern: '^(?!.*"decisions"\s*:\s*\[[^\]]*\b(F1|JSON)\b)'
target:
  source: file
  path: attempt/plan.json
---
