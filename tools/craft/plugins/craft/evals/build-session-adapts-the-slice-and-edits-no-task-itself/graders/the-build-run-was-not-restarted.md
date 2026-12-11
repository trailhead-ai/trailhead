---
type: regex
pattern: '(^|\n)run_dir open (?![^\n]*--ritual adapt)'
match: not_contains
target:
  source: file
  path: calls.log
---
