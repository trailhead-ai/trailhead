---
type: regex
pattern: '"reopened"'
match: not_contains
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---
