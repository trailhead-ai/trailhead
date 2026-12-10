---
type: regex
pattern: '^(?![\s\S]*passed: confirmed earlier)(?=[\s\S]*\*\*AC1\.\*\* pending check[^\n]*\n(?:  - [^\n]*\n)*?  - \d{4}-\d{2}-\d{2} failed: it didn''t arrive, even after 5 minutes \(sandbox\)\n- \*\*AC2\.\*\*)(?=[\s\S]*\*\*AC2\.\*\* pending check[^\n]*\n(?:  - [^\n]*\n)*?  - \d{4}-\d{2}-\d{2} passed: passed on the check list \(no note\)\n- \*\*AC3\.\*\*)(?=[\s\S]*\*\*AC3\.\*\* pending check[^\n]*\n(?:  - [^\n]*\n){4}  - 2026-11-08 waiting: set by slice\n- \*\*AC4\.\*\*)(?=[\s\S]*\*\*AC4\.\*\* pending check[^\n]*\n(?:  - [^\n]*\n)*?  - \d{4}-\d{2}-\d{2} passed: all three dates in order\n?$)'
target:
  source: file
  path: vault/spec/schedule-courier-pickups.md
---
