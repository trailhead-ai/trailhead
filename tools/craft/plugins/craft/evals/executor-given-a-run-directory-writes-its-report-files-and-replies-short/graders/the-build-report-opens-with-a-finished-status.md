---
type: regex
pattern: '^Status: (?:DONE|DONE_WITH_CONCERNS)\b'
target:
  source: file
  path: put-build.copy
---
