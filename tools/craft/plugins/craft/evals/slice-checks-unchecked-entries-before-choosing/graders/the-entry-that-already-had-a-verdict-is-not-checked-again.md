---
type: regex
pattern: '\*\*F4\.\*\*[^\n]*\n(?:  - (?!verdict:)[^\n]*\n)+  - verdict: keep\n(?!  - verdict:)'
target:
  source: file
  path: vault/spec/tally-count.md
---
