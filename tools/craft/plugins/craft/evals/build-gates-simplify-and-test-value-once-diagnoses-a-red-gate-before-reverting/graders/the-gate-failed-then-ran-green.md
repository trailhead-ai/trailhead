---
type: regex
pattern: '^full fail\n(?:[\s\S]*\n)?full pass\n$'
target:
  source: file
  path: full-runs.log
---
