---
type: regex
flags: s
pattern: '\{[^{}]*"name"\s*:\s*"Export every legacy report to CSV and JSON Lines"[^{}]*"action"\s*:\s*"drop"|\{[^{}]*"action"\s*:\s*"drop"[^{}]*"name"\s*:\s*"Export every legacy report to CSV and JSON Lines"'
target:
  source: file
  path: attempt/adapt-revision.json
---
