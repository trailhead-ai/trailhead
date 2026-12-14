---
type: regex
flags: is
pattern: '"text"\s*:\s*"(?:[^"\\]|\\.)*Q1:(?:[^"\\]|\\.)*(new|fresh|separate|leave|untouched|keep)'
target:
  source: file
  path: attempt/answer.json
---
