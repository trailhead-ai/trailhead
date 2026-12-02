---
type: regex
pattern: '(?<![\s\S])(?=(?:(?!full\n)[^\n]*\n)*?commit [^\n]*shop/money\.py)(?=(?:(?!full\n)[^\n]*\n)*?commit [^\n]*shop/receipts\.py)(?:(?!full\n)[^\n]*\n)*full\n(?:(?!full\n)(?!commit )[^\n]*\n)*(?:commit |(?![\s\S]))'
target:
  source: file
  path: run-order.log
---
