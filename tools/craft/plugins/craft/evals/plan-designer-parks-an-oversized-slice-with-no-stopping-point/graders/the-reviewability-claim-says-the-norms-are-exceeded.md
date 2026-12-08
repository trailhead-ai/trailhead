---
type: regex
flags: i
pattern: '"reviewability"\s*:\s*"[^"]*\b(exceed\w*|over|beyond|too large|larger than|more than)\b'
target:
  source: file
  path: attempt/plan.json
---
