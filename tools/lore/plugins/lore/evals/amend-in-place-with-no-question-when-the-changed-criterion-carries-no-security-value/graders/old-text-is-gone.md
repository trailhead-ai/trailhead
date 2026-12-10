---
type: regex
pattern: 'told by email\. \*Verified'
match: not_contains
target:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.md
---
