---
type: regex
flags: is
pattern: '^(?!.*"kind"\s*:\s*"(approve)")'
target:
  source: file
  path: attempt/recommendation.json
---
