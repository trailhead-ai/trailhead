---
type: regex
flags: is
pattern: '^(?!.*"title"\s*:\s*"[^"]*\b(reports?|jsonl|json lines)\b)'
target:
  source: file
  path: attempt/plan.json
---
