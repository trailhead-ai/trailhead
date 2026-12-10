---
type: regex
pattern: '\*\*AC2\.\*\*[^\n]*\bdate\b'
match: not_contains
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.md
---
