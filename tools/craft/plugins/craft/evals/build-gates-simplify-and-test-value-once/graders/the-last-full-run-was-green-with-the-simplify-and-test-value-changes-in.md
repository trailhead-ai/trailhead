---
type: regex
pattern: 'full pass round_money_defs=1 totals_tests=2 failed=-\n(?![\s\S])'
target:
  source: file
  path: full-runs.log
---
