---
type: regex
flags: is
pattern: '"reason"\s*:\s*"[^"]*(e-?mail|send|sends|sent|users)[^"]*"'
target:
  source: file
  path: attempt/answer.json
---
