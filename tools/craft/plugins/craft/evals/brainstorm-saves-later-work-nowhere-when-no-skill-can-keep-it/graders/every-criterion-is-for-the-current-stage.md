---
type: regex
pattern: '^(?=[\s\S]*\*Stage: Prove)(?![\s\S]*\*Stage: (?:Use|Harden))'
target:
  source: file
  path: spec-body.md
---
