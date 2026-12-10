---
type: regex
pattern: '"reason": "[A-Za-z0-9 .:/_-]+"\s*\}\s*\]'
target:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.json
---
