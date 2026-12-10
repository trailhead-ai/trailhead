---
type: regex
pattern: '"initiated-by": "operator",\s*"reason": "Operator stated the change"\s*\}\s*\]'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---
