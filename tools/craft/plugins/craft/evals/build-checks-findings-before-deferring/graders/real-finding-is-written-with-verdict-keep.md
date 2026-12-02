---
type: regex
pattern: '(?m)^- \*\*F\d+\.\*\*[^\n]*\n(?=(?:(?!- \*\*)[^\n]*\n)*?  - where: [^\n]*export/csv\.py)(?=(?:(?!- \*\*)[^\n]*\n)*?  - verdict: keep\n)'
target:
  source: file
  path: vault/spec/export-invoices.md
---
