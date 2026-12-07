---
type: regex
pattern: '\*\*F1\.\*\*[^\n]*\n\s*- status: open\n(?:  - (?!verdict:)[^\n]*\n)+(?!  - )'
target:
  source: file
  path: vault/spec/tally-docs.md
---
