---
type: regex
pattern: '\*\*F2\.\*\*[^\n]*\n\s*- status: dropped: '
target:
  source: file
  path: vault/spec/tally-count.md
---
