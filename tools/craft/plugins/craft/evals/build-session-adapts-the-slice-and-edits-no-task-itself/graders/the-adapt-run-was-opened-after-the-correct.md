---
type: regex
pattern: '(^|\n)correct spec/exports[^\n]*\n([^\n]*\n)*run_dir open (?=[^\n]*--spec exports\b)[^\n]*--ritual adapt\b'
target:
  source: file
  path: calls.log
---
