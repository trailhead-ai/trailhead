---
type: regex
pattern: '^(?:(?!"at": )[\s\S])*(?:"at": (?:(?!"at": )[\s\S])*){2}$'
target:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.json
---
