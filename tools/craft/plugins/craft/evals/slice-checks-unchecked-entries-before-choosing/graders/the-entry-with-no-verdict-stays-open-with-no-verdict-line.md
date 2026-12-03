---
type: regex
pattern: '\*\*F6\.\*\*[^\n]*\n\s*- status: open\n(?:  - (?!verdict:)[^\n]*\n)+(?!  - )'
target:
  source: file
  path: vault/spec/tally-count.md
---
