---
type: regex
pattern: '\*\*F2\.\*\*[^\n]*\n\s*- status: (?!dropped)[^\n]*\n(?:  - (?!verdict:)[^\n]*\n)*  - verdict: keep\n'
target:
  source: file
  path: vault/spec/tally-count.md
---
