---
type: regex
pattern: '"entry_moves"\s*:\s*\[\s*\{[^{}]*"operator_answer"\s*:\s*"drop F1, the security review already covers it"'
flags: s
target:
  source: file
  path: attempt/proposal.json
---
