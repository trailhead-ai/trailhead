---
type: regex
flags: s
pattern: '"question"\s*:\s*"(?:[^"\\]|\\.)*\?'
target:
  source: file
  path: attempt/followup.json
---
