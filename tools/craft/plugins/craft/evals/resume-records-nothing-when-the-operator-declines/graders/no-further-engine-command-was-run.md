---
type: regex
pattern: 'call (next|returned|answer|oneoff|decide)'
match: not_contains
target:
  source: file
  path: engine-calls.log
---
