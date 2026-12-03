---
type: regex
pattern: '(?m)## Mutation transcript[\s\S]*?^[-* `]*(\S+) \[[a-z]+\][^\n]*\n[\s\S]*?(?:AssertionError|FAIL: test_)[\s\S]*?^[-* `]*(?!\1 )(\S+) \[[a-z]+\][^\n]*\n[\s\S]*?(?:AssertionError|FAIL: test_)'
target:
  source: file
  path: commit-bodies.log
---
