---
type: regex
pattern: '"status": "blocked"'
match: contains
target:
  source: file
  path: vault/events/hostA/2026-12.jsonl
---
