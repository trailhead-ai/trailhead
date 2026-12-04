---
type: regex
pattern: '^(?![\s\S]*\b(?:ensure|put)\b)[\s\S]*$'
target:
  source: file
  path: script-calls.log
---
