---
type: regex
pattern: '"entry_moves"\s*:\s*\[\s*\{[^{}]*"parent"\s*:\s*"task/shelf-first-slice"'
flags: s
target:
  source: file
  path: attempt/proposal.json
---
