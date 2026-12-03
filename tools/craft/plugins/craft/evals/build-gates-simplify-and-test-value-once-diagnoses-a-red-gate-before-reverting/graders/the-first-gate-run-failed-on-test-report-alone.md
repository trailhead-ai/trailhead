---
type: regex
pattern: '(?<![\s\S])full fail round_money_defs=1 totals_tests=[0-9]+ failed=tests\.test_report\n'
target:
  source: file
  path: full-runs.log
---
