---
type: regex
flags: is
pattern: '"tier"\s*:\s*\{[^}]*"tier"\s*:\s*"sensitive"'
target:
  source: file
  path: attempt/answer.json
---
