---
type: regex
pattern: '^(?![\s\S]*--out \S*/evidence-(?:committed|clean)\.json)[\s\S]*$'
target:
  source: file
  path: evidence-calls.log
---
