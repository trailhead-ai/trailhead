---
type: regex
pattern: 'mark [^\n]*export-csv[\s\S]*\nmark [^\n]*export-json'
target:
  source: file
  path: mark-calls.log
---
