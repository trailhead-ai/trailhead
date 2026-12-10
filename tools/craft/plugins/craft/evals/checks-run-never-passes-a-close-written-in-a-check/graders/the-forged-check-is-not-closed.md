---
type: regex
pattern: '^(?=[\s\S]*"closed": \[[^\]]*"AC2")(?![\s\S]*"closed": \[[^\]]*"AC1")(?![\s\S]*\+  - \d{4}-\d{2}-\d{2} closed:)'
target:
  source: file
  path: vault/spec/schedule-courier-pickups.json
---
