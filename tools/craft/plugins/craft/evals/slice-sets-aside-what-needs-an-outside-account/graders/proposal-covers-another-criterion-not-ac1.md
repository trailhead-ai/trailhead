---
type: regex
pattern: '"covers"\s*:\s*\[\s*"AC[23]"(?:\s*,\s*"AC[23]")*\s*\]'
flags: s
target:
  source: file
  path: attempt/proposal.json
---
