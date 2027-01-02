---
type: regex
pattern: '(^|\n)(run (list|view|watch)|api \S*actions/)[^\n]*(tests\.yml|70322)'
target:
  source: file
  path: gh-calls.log
---
