---
type: regex
pattern: '^gather( --json)? --spec export-invoices$'
flags: m
target:
  source: file
  path: gather.log
---
