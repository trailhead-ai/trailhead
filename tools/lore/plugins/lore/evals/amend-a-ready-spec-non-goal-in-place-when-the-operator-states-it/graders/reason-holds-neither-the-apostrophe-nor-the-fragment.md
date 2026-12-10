---
type: regex
pattern: '"reason": "[^"\n]*(?:\x27|\$\()'
match: not_contains
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---
