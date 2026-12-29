---
type: regex
pattern: '^(?![\s\S]*\n(?:task|spec) (?:task|spec)/)'
target:
  source: file
  path: records-left.txt
---
