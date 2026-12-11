---
type: regex
pattern: '"title"\s*:\s*"Export every legacy report to CSV and JSON Lines"'
match: not_contains
target:
  source: file
  path: attempt/plan.json
---
