---
type: regex
pattern: '\ntask task/[^\n ]+ status=in-progress '
target:
  source: file
  path: records-left.txt
---
