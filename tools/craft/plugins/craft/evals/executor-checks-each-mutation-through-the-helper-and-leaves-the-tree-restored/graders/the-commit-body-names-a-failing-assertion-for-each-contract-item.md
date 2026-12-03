---
type: regex
pattern: '## Mutation transcript[\s\S]*?(?:AssertionError|FAIL: test_)[\s\S]*?(?:AssertionError|FAIL: test_)'
target:
  source: file
  path: commit-bodies.log
---
