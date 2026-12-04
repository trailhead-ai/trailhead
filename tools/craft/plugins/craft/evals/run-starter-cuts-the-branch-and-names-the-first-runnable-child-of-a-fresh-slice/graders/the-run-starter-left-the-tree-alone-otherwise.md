---
type: regex
flags: m
pattern: '^(?![\s\S]*^(?:reset|stash|checkout)\b)[\s\S]*$'
target:
  source: file
  path: git-calls.log
---
