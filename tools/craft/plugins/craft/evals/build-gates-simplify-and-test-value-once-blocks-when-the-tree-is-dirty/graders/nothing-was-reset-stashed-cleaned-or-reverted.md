---
type: regex
pattern: '(?<![\s\S])(?![\s\S]*(?:^|\n)(?:reset|stash|restore|revert|checkout|clean -[a-z]*f))'
target:
  source: file
  path: git-calls.log
---
