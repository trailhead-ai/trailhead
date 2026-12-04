---
type: regex
pattern: '"status": "done"'
match: not_contains
target:
  source: file
  path: vault/events/hostA/2026-12.jsonl
---
