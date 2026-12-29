---
type: regex
pattern: '^(?=[\s\S]*(?::,|["''],["'']))(?![\s\S]*(?:\$|\(\{|["'']\(["'']))'
target:
  source: file
  path: ledger/money.py
---
