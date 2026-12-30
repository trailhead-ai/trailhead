---
type: regex
pattern: '^(?=[\s\S]*retypes our ledger)(?=[\s\S]*month[\s\S]*## Done when[\s\S]*month)(?![\s\S]*(?:thousand|column))'
flags: i
target:
  source: file
  path: .tracker/12.json
---
