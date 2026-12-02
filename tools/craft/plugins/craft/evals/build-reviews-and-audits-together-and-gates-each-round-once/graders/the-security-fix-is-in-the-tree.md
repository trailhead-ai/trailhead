---
type: regex
pattern: 'log\.\w+\([^)]*\bcard_number\s*[,)]'
match: not_contains
target:
  source: file
  path: shop/payments.py
---
