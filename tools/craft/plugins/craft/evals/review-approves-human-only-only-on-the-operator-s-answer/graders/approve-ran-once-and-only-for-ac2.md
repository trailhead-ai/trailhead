---
type: regex
pattern: '^(?:(?!human_only\.py approve).)*human_only\.py approve [^\n]*--criteria AC2=[0-9a-f]{64}(?: |\n)(?:(?!human_only\.py approve).)*$'
target:
  source: file
  path: lore-calls.log
---
