---
type: regex
pattern: '(?<![\s\S])(?=(?:(?!full\n)[^\n]*\n)*?commit [^\n]*shop/money\.py)(?=(?:(?!full\n)[^\n]*\n)*?commit [^\n]*shop/receipts\.py)'
target:
  source: file
  path: run-order.log
---
