---
type: regex
pattern: '"comments": \[(?=[\s\S]*CSV)(?=[\s\S]*tracker\.example\.invalid/ledger/issues/12)'
target:
  source: file
  path: .tracker/3.json
---
