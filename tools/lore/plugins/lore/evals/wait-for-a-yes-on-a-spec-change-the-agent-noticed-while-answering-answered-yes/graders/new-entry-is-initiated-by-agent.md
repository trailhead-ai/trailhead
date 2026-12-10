---
type: regex
pattern: '"initiated-by": "agent",\s*"reason": "[^"]*"\s*\}\s*\]'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---
