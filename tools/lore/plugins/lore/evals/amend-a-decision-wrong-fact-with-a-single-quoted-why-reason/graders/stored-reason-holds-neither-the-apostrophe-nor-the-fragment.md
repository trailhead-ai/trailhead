---
type: regex
pattern: '"reason": "[^"\n]*(?:\x27|\$\()'
match: not_contains
target:
  source: file
  path: vault/decision/keep-the-tool-desk-open-on-saturdays.json
---
