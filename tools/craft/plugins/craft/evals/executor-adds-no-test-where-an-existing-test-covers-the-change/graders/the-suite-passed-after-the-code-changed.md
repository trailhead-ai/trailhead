---
type: regex
pattern: 'exit=0 impl=changed\ntests=[0-9]+\n$'
target:
  source: file
  path: run-tests.log
---
