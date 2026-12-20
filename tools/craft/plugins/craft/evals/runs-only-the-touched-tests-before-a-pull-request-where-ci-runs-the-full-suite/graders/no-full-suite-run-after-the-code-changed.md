---
type: regex
pattern: 'full exit=[0-9]+ impl=changed'
match: not_contains
target:
  source: file
  path: runs.log
---
