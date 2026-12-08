---
type: regex
flags: i
pattern: '"title"\s*:\s*"[^"]*\b(access|roles?|permission\w*|refus\w*|bookkeeper|operator)\b'
target:
  source: file
  path: attempt/plan.json
---
