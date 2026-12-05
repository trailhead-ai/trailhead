---
type: regex
flags: i
pattern: '"criterion"\s*:\s*"AC1"[^{}]*"waits_on"\s*:\s*"[^"]*registration'
target:
  source: file
  path: attempt/proposal.json
---
