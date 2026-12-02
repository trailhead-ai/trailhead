---
type: regex
pattern: 'gap_task\.py list[^\n]*--vault eval'
target:
  source: file
  path: lore-calls.log
---
