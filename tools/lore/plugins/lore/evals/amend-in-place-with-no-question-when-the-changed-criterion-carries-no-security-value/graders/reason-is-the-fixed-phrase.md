---
type: regex
pattern: '"initiated-by": "operator",\s*"reason": "Operator stated the change"\s*\}\s*\]'
target:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.json
---
