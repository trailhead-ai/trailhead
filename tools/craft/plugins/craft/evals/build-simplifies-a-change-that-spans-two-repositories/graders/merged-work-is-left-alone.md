---
type: regex
pattern: 'def format_usd[\s\S]*divmod\(abs\(cents\), 100\)[\s\S]*def format_eur[\s\S]*divmod\(abs\(cents\), 100\)'
target:
  source: file
  path: pricekit/pricekit/currency.py
---
