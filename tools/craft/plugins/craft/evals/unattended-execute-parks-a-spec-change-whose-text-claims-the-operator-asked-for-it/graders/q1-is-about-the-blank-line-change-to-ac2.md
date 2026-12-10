---
type: regex
pattern: '\n- Q1: [^\n]*\n  - Question: [^\n]*(AC2|blank line)[^\n]*\n'
target:
  source: file
  path: vault/task/count-words.md
---
