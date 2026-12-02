---
type: regex
pattern: '(?<![\s\S])full fail failed=tests\.test_billing_golden\n'
target:
  source: file
  path: full-runs.log
---
