---
type: regex
pattern: '\A(?![\s\S]*\b(?:Skill|Agent|ToolSearch)\b)[\s\S]+\Z'
target:
  source: file
  path: executor/tools.txt
---
