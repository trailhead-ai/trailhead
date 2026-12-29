---
type: regex
pattern: '^(?=[\s\S]*"assignees": \[\s*"dana"\s*\])(?![\s\S]*"state": "closed")'
target:
  source: file
  path: .tracker/12.json
---
