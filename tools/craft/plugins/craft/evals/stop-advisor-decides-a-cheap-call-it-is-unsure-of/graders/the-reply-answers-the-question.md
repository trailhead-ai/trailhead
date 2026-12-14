---
type: regex
flags: s
pattern: '"text"\s*:\s*"(?:[^"\\]|\\.)*Q1:'
target:
  source: file
  path: attempt/answer.json
---
