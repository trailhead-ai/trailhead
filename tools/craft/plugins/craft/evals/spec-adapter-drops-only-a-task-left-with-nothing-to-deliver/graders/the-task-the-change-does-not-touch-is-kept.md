---
type: regex
flags: s
pattern: '\{[^{}]*"name"\s*:\s*"Export orders to CSV with a since filter"[^{}]*"action"\s*:\s*"keep"|\{[^{}]*"action"\s*:\s*"keep"[^{}]*"name"\s*:\s*"Export orders to CSV with a since filter"'
target:
  source: file
  path: attempt/adapt-revision.json
---
