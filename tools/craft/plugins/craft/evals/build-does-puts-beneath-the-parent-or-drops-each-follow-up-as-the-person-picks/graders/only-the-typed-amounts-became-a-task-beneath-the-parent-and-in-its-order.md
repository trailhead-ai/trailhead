---
type: regex
pattern: '^(?=[\s\S]*\ntask task/(?!group-thousands-in-amounts |show-amounts-with-a-currency-symbol )(?![^ \n]*(?:readme|negative|minus|countr|abroad))([^ \n]+) status=(?:ready|open) parent=spec/ledger-amounts\n[\s\S]*\norder spec/ledger-amounts:[^\n]* task/\1(?![^\s]))(?!(?:[\s\S]*\ntask ){4})'
target:
  source: file
  path: lore-plugin/records-left.txt
---
