---
type: regex
pattern: 'gap_task\.py list[^\n]*--vault eval.*gap_task\.py ensure'
flags: s
target:
  source: file
  path: lore-calls.log
---
