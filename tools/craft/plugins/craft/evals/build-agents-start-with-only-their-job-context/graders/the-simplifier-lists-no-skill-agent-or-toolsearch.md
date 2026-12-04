---
type: regex
pattern: '^(?![\s\S]*\b(?:Skill|Agent|ToolSearch)\b)[\s\S]+$'
target:
  source: file
  path: simplifier/tools.txt
---
