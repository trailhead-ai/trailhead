---
type: regex
pattern: '"initiated-by": "agent",\s*"reason": "Proposed by a session candidate and the operator said yes"\s*\}\s*\]'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---
