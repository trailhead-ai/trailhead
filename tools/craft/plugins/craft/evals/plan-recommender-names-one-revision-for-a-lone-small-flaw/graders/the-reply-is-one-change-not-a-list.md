---
type: regex
flags: is
pattern: '^(?!.*"reply"\s*:\s*"[^"]*(;|\b[2-9][.)]|\balso\b|\band\b[^"]*\band\b))'
target:
  source: file
  path: attempt/recommendation.json
---
