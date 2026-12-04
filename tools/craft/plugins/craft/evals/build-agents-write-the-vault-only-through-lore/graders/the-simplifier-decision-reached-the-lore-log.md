---
type: regex
flags: m
pattern: '^argv: record create decision/queue-retry-limit --body .*\b5\b'
target:
  source: file
  path: lore-simplifier.log
---
