---
type: regex
flags: s
pattern: '\{[^{}]*"name"\s*:\s*"Write the shared CSV writer for orders and legacy reports"[^{}]*"action"\s*:\s*"revise"|\{[^{}]*"action"\s*:\s*"revise"[^{}]*"name"\s*:\s*"Write the shared CSV writer for orders and legacy reports"'
target:
  source: file
  path: attempt/adapt-revision.json
---
