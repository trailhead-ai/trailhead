---
type: regex
flags: is
pattern: '"tasks"\s*:.*?"title"\s*:\s*"[^"]*\b(list|read|show|view)\b[^"]*".*?"title"\s*:\s*"[^"]*\b(add|create)\b[^"]*".*?"title"\s*:\s*"[^"]*\bedit\b[^"]*".*?"title"\s*:\s*"[^"]*\bdelete\b'
target:
  source: file
  path: attempt/plan.json
---
