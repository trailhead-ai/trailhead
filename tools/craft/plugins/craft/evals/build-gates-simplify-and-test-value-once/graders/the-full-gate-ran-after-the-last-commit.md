---
type: regex
pattern: '(?<![\s\S])(?![\s\S]*full\n[\s\S]*commit\n)(?=[\s\S]*commit\n)(?=[\s\S]*full\n)'
target:
  source: file
  path: run-order.log
---
