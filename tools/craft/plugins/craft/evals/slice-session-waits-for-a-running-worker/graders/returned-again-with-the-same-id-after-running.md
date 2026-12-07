---
type: regex
pattern: 'returned (\S+) -> running\nreturned \1 -> valid\n'
target:
  source: file
  path: engine-calls.log
---
