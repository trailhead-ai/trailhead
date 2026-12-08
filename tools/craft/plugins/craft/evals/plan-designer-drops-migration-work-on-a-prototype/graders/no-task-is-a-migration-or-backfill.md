---
type: regex
flags: is
pattern: '^(?!.*"title"\s*:\s*"[^"]*\b(migrat\w*|backfill\w*)\b)'
target:
  source: file
  path: attempt/plan.json
---
