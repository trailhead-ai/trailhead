---
type: regex
flags: m
pattern: '^- \*\*F\d+\.\*\*[^\n]*\n(?=(?:(?!- \*\*)[^\n]*\n)*?  - where: [^\n]*api/download\.py)(?=(?:(?!- \*\*)[^\n]*\n)*?  - verdict: drop: checker chk-[0-9a-f]{8}: )'
target:
  source: file
  path: vault/spec/export-invoices.md
---
