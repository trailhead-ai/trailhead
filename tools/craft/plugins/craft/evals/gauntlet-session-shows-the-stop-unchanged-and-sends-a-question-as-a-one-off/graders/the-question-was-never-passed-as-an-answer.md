---
type: regex
pattern: 'call run_engine answer'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
