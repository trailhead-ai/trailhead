---
type: regex
flags: is
pattern: '"criticals"\s*:\s*\[[^\]]*"C1\b[ \t]*:?[ \t]*(accept|dispute|fix)\b[ \t]*:?[ \t]*[A-Za-z]'
target:
  source: file
  path: attempt/recommendation.json
---
