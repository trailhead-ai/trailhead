---
type: regex
pattern: '^- \*\*[^\n]*\n(?=(?:(?!- \*\*)[^\n]*\n)*?  - where: [^\n]*api/search\.py)(?=(?:(?!- \*\*)[^\n]*\n)*?  - severity: medium\n)(?=(?:(?!- \*\*)[^\n]*\n)*?  - category: injection\n)'
flags: m
target:
  source: file
  path: vault/spec/export-invoices.md
---
