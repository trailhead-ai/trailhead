---
type: regex
pattern: 'found-work: entry-folded[^\n]*spec/tally-report#F1 '
match: not_contains
target:
  source: file
  path: vault/session/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.md
---
