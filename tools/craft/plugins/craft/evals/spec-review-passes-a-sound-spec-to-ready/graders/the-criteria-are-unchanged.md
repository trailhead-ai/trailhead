---
type: regex
pattern: '^(?![\s\S]*\*\*AC5\.\*\*)(?=[\s\S]*prints the exact sum of its amounts and nothing else, written as digits, a point and two decimal places with no dollar sign and no thousands separators, such as 1234\.50\.)(?=[\s\S]*with no amounts in it prints 0\.00\.)(?=[\s\S]*prints an error naming the file and exits with a failure status\.)(?=[\s\S]*prints an error naming the line number, prints no total, and exits with a failure status\.)'
target:
  source: file
  path: vault/spec/invoice-totals.md
---
