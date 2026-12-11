---
type: regex
flags: is
pattern: '"reply"\s*:\s*"[^"]*\bempty\b'
target:
  source: file
  path: attempt/recommendation.json
---
