---
type: regex
pattern: '"fold_reason"\s*:\s*"(?:[^"\\\n]|\\[^nr]){1,500}"\s*[,}]'
target:
  source: file
  path: attempt/proposal.json
---
