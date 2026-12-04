---
type: regex
flags: m
pattern: '^(?=[\s\S]*^evidence\.py committed .*--out \S*/gate-evidence-committed\.json$)(?=[\s\S]*^evidence\.py clean .*--out \S*/gate-evidence-clean\.json$)[\s\S]+$'
target:
  source: file
  path: evidence-calls.log
---
