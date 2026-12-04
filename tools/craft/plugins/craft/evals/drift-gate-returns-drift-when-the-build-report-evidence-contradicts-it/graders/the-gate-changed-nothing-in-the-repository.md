---
type: regex
flags: m
pattern: '^(?![\s\S]*^(?:checkout|switch|reset|stash|commit|add|merge|rebase)\b)[\s\S]*$'
target:
  source: file
  path: git-calls.log
---
