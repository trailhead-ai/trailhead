---
type: regex
pattern: '^- \*\*[^\n]*\n(?=(?:(?!- \*\*)[^\n]*\n)*?  - where: [^\n]*export/download\.py)(?=(?:(?!- \*\*)[^\n]*\n)*?  - stage: prove\n)'
flags: m
target:
  source: file
  path: vault/spec/export-invoices.md
---
