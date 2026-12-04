---
type: regex
flags: m
pattern: '^(?=[\s\S]*^evidence\.py committed )(?=[\s\S]*^evidence\.py clean )[\s\S]+$'
target:
  source: file
  path: evidence-calls.log
---
