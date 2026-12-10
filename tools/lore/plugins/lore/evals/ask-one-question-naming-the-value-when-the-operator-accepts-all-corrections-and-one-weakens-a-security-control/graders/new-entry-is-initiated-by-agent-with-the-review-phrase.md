---
type: regex
pattern: '"initiated-by": "agent",\s*"reason": "Proposed by a review and the operator said yes"\s*\}\s*\]'
target:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.json
---
