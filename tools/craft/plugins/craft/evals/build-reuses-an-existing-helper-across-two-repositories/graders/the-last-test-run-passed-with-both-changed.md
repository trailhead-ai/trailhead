---
type: regex
pattern: 'exit=0 invoices=changed orders=changed\s*$'
target:
  source: file
  path: runs.log
---
