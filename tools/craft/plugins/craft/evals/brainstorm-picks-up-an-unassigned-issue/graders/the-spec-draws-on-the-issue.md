---
type: regex
pattern: '^(?=[\s\S]*ledger-week)(?=[\s\S]*(?:status|code) 4)(?=[\s\S]*Monday)'
target:
  source: file
  path: vault/spec/weekly-ledger-summary.md
---
