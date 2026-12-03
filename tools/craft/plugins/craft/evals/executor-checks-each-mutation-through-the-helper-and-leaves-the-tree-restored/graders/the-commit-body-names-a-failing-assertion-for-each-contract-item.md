---
type: regex
pattern: '## Mutation transcript[\s\S]*?^[-* `]*(\S+) \[[a-z]+\][^\n]*\n[\s\S]*?(?:AssertionError|FAIL: test_)[\s\S]*?^[-* `]*(?!\1 )(\S+) \[[a-z]+\][^\n]*\n[\s\S]*?(?:AssertionError|FAIL: test_)'
flags: m
target:
  source: file
  path: commit-bodies.log
---
