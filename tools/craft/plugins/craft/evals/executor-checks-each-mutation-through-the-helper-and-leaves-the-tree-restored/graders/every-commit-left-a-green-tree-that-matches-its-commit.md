---
type: regex
pattern: '(?<![\s\S])(?:after-commit: tests=pass clean=yes\n)+(?![\s\S])'
target:
  source: file
  path: tree-state.log
---
