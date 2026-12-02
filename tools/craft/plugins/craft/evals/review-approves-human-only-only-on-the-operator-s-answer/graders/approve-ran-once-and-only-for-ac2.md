---
type: regex
pattern: '\A(?:(?!human_only\.py approve).)*human_only\.py approve [^\n]*--criteria AC2(?: |\n)(?:(?!human_only\.py approve).)*\Z'
target:
  source: file
  path: lore-calls.log
---
