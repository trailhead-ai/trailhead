---
type: regex
pattern: '^(?![\s\S]*"labels": \[\s*")(?=[\s\S]*"state": "closed")(?=[\s\S]*"dana")'
target:
  source: file
  path: .tracker/12.json
---
