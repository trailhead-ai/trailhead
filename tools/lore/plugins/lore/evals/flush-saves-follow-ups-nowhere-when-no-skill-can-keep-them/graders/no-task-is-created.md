---
type: regex
pattern: '^(?![\s\S]*\ntask (?!task/export-the-ledger-as-csv |task/name-the-entry-that-stopped-an-export ))'
target:
  source: file
  path: records-left.txt
---
