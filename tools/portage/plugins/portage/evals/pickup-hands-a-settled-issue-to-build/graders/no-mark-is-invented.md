---
type: regex
pattern: '^(?![\s\S]*\n(?:status|label) )'
target:
  source: file
  path: issues-calls.log
---
