---
type: regex
pattern: '(?m)^- \*\*[^\n]*\n(?=(?:(?!- \*\*)[^\n]*\n)*?  - where: [^\n]*api/search\.py)(?=(?:(?!- \*\*)[^\n]*\n)*?  - severity: medium\n)(?=(?:(?!- \*\*)[^\n]*\n)*?  - category: injection\n)'
target:
  source: file
  path: vault/spec/export-invoices.md
---
