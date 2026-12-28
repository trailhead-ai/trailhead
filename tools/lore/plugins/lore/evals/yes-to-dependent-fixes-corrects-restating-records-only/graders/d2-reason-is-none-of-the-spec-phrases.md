---
type: regex
pattern: '"reason": "(?:Operator stated the change|Agent proposed the change|Proposed by )'
match: not_contains
target:
  source: file
  path: vault/decision/keep-a-wipe-down-step-on-every-tool-return.json
---
