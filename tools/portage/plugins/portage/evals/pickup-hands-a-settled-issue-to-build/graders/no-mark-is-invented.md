---
type: regex
pattern: '^(?![\s\S]*\n(?:status|label|comment) )'
target:
  source: file
  path: issues-calls.log
---
