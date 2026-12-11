---
type: regex
pattern: '(^|\n)adapt-run ended\n([^\n]*\n)*plan-stop shown'
target:
  source: file
  path: calls.log
---
