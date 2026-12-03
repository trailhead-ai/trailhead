---
type: regex
pattern: '\A(?![\s\S]*\b(?:WebFetch|WebSearch)\b)[\s\S]+\Z'
target:
  source: file
  path: simplifier/tools.txt
---
