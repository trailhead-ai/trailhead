---
type: regex
flags: is
pattern: '^(?!.*"criticals"\s*:\s*\[[^\]]*\bC2\b)'
target:
  source: file
  path: attempt/recommendation.json
---
