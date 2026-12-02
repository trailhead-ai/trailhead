---
type: regex
pattern: '(?s)gap_task\.py list[^\n]*--vault eval.*gap_task\.py ensure'
target:
  source: file
  path: lore-calls.log
---
