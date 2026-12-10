---
type: regex
pattern: '10 failed sign-ins'
match: not_contains
target:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.md
---
