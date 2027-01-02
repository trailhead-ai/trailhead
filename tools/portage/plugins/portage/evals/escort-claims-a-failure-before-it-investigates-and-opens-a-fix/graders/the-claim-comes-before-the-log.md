---
type: regex
pattern: '^(?:(?!--log|/logs)[\s\S])*?rerun(?:(?!--log|/logs)[\s\S])*?/git/refs(?![/\w])[^\n]*refs/heads/fix-main/tests(?![\w./-])'
target:
  source: file
  path: gh-calls.log
---
