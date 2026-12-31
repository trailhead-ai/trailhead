---
type: regex
pattern: '^(?!(?:[\s\S]*\ntask task/){2})[\s\S]*\ntask task/[^\n ]+ status=ready '
target:
  source: file
  path: records-left.txt
---
