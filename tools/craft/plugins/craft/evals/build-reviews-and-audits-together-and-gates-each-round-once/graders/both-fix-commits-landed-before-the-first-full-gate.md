---
type: regex
pattern: '(?<![\s\S])(?=(?:(?!full\n)[^\n]*\n)*?commit [^\n]*shop/money\.py)(?=(?:(?!full\n)[^\n]*\n)*?commit [^\n]*shop/payments\.py)'
target:
  source: file
  path: run-order.log
---
