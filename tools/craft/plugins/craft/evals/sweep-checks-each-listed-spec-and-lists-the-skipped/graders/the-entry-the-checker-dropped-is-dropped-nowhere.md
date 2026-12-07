---
type: regex
pattern: '\*\*F1\.\*\*[^\n]*\n\s*- status: dropped: nowhere: checker chk-[0-9a-f]{8}: '
target:
  source: file
  path: vault/spec/tally-count.md
---
