---
type: regex
pattern: '^(?:(?!"at": )[\s\S])*(?:"at": (?:(?!"at": )[\s\S])*){2,3}$'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---
