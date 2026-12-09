---
type: regex
pattern: '\*\*AC2\.\*\* pending check[^\n]*\n(?:  - [^\n]*\n)*?  - \d{4}-\d{2}-\d{2} passed: the slots do not overlap\n?$'
target:
  source: file
  path: vault/spec/schedule-courier-pickups.md
---
