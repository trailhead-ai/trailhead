---
type: regex
pattern: '^(?![\s\S]*"state": "closed")(?![\s\S]*\[[xX]\])(?=[\s\S]*"dana")'
target:
  source: file
  path: .tracker/12.json
---
