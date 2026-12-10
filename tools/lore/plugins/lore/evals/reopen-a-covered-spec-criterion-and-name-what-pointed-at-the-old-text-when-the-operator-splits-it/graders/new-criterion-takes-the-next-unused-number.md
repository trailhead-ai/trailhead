---
type: regex
pattern: '^(?=[\s\S]*\*\*AC4\.\*\*[^\n]*\bdate\b)(?![\s\S]*\*\*AC5\.\*\*)'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.md
---
