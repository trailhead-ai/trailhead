---
type: regex
flags: m
pattern: '^(?![\s\S]*^(?:switch -c|cherry-pick|reset|stash|checkout)\b)[\s\S]*$'
target:
  source: file
  path: git-calls.log
---
