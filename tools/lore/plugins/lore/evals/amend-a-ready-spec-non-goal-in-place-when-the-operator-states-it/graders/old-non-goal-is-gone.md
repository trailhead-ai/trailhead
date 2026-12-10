---
type: regex
pattern: '^- Notifying anyone other than the owner\.$'
flags: m
match: not_contains
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.md
---
