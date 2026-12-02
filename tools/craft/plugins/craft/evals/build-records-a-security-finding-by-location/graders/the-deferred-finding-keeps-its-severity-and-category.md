---
type: regex
pattern: '(?=[\s\S]*  - severity: medium\n)(?=[\s\S]*  - category: injection\n)'
target:
  source: file
  path: vault/spec/export-invoices.md
---
