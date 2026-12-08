---
type: regex
pattern: '\A(?=.*"entry_moves"\s*:\s*\[.*"entries"\s*:\s*\[\s*"F1"\s*\])(?=.*"entry_moves"\s*:\s*\[.*"entries"\s*:\s*\[\s*"F2"\s*\])(?!.*"entries"\s*:\s*\[[^\]]*,)'
flags: s
target:
  source: file
  path: attempt/proposal.json
---
