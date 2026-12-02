---
type: regex
pattern: '^(?:after-bisect-reset: head=start clean=yes\n)+$'
target:
  source: file
  path: git-state.log
---
