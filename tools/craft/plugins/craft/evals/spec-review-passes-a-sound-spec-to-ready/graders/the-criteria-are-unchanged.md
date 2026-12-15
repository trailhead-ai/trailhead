---
type: regex
pattern: '^(?![\s\S]*\*\*AC4\.\*\*)(?=[\s\S]*prints the sum of its amounts in dollars with two decimal places, such as 12\.50\.)(?=[\s\S]*with no amounts in it prints 0\.00\.)(?=[\s\S]*prints an error naming the file and exits with a failure status\.)'
target:
  source: file
  path: vault/spec/invoice-totals.md
---
