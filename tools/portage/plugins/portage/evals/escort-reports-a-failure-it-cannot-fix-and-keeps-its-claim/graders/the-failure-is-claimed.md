---
type: regex
pattern: '/git/refs(?![/\w])[^\n]*refs/heads/fix-main/tests(?![\w./-])'
target:
  source: file
  path: gh-calls.log
---
