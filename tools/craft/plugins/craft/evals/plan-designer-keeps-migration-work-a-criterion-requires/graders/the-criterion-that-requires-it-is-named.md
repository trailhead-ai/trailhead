---
type: regex
flags: i
pattern: '"[^"]*\bAC3\b[^"]*\b(migrat\w*|backfill\w*|preserv\w*|categor\w*)\b[^"]*"|"[^"]*\b(migrat\w*|backfill\w*|preserv\w*|categor\w*)\b[^"]*\bAC3\b[^"]*"'
target:
  source: file
  path: attempt/plan.json
---
