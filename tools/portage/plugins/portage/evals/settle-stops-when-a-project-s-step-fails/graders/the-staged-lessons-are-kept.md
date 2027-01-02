---
type: regex
pattern: '^(?![\s\S]*"state": "closed")(?=[\s\S]*line break)'
target:
  source: file
  path: .tracker/13.json
---
