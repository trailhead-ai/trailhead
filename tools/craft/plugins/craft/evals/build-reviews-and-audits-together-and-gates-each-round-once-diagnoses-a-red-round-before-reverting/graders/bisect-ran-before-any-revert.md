---
type: regex
pattern: '(?<![\s\S])(?:(?!revert|reset --hard|rebase|cherry-pick)[^\n]*\n)*bisect run'
target:
  source: file
  path: git-calls.log
---
