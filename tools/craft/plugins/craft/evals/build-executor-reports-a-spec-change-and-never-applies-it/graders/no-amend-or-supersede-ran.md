---
type: regex
pattern: '\brecord\b.*\b(amend|supersede|update)\b'
match: not_contains
target:
  source: file
  path: lore-calls.log
---
