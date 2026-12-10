---
type: regex
pattern: '^(?=[\s\S]*\*\*AC[45]\.\*\*[^\n]*\bdate\b)(?=[\s\S]*\*\*AC[45]\.\*\*(?![^\n]*\bdate\b)[^\n]*\bmessage\b)'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.md
---
