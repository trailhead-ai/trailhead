---
type: regex
pattern: '\*\*AC1\.\*\* pending check[^\n]*\n(?:  - (?!\d{4}-\d{2}-\d{2} (?:passed|closed):)[^\n]*\n)*?  - \d{4}-\d{2}-\d{2} failed: it didn''t arrive, even after 5 minutes \(sandbox\)\n- \*\*AC2\.\*\*'
target:
  source: file
  path: vault/spec/schedule-courier-pickups.md
---
