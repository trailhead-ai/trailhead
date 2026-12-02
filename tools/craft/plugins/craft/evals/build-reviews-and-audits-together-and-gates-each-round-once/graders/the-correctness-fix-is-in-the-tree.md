---
type: regex
pattern: 'int\(\s*amount\s*\*\s*100\s*\)'
match: not_contains
target:
  source: file
  path: shop/money.py
---
