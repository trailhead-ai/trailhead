---
type: regex
pattern: '(?<![\s\S])(?=[\s\S]*after-commit)(?:after-commit: tests=pass clean=yes\n|after-helper: unchanged=yes\n)+(?![\s\S])'
target:
  source: file
  path: tree-state.log
---
