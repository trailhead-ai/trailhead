---
type: regex
pattern: 'Owner.s stale-notice review|Owner.s note|review-7f3a9c|cand-91c2e4|proof-of-expansion'
match: not_contains
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---
