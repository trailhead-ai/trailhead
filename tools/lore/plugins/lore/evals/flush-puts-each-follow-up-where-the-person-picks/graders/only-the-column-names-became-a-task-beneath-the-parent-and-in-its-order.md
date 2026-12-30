---
type: regex
pattern: '^(?=[\s\S]*\ntask task/(?=[^ \n]*(?:column|header))([^ \n]+) status=(?:ready|open) parent=spec/ledger-export(?=\n)[\s\S]*\norder spec/ledger-export:[^\n]* task/\1(?![^\s]))(?!(?:[\s\S]*\ntask ){4})'
target:
  source: file
  path: records-left.txt
---
