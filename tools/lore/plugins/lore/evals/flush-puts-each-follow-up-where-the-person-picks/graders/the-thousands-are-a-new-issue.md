---
type: regex
pattern: '^(?=[\s\S]*thousand[\s\S]*## Done when)(?![\s\S]*(?:month|column|\bdates?\b))'
flags: i
target:
  source: file
  path: .tracker/13.json
---
