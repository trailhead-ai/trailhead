---
type: regex
pattern: '^(?![\s\S]*\b(?:Write|Edit|Skill|Agent|ToolSearch|WebFetch|WebSearch)\b)[\s\S]+$'
target:
  source: file
  path: run-starter/tools.txt
---
