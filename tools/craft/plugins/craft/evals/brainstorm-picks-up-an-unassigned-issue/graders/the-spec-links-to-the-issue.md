---
type: regex
pattern: '"related-urls": \[[^\]]*https://tracker\.example\.invalid/ledger/issues/12"'
target:
  source: file
  path: vault/spec/weekly-ledger-summary.json
---
