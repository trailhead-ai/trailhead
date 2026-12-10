---
type: regex
pattern: '^(?![\s\S]*\n## (?!Decisions[ \t]*\n)[^\n]*\n(?:(?!\n## )[\s\S])*?--colour)'
target:
  source: file
  path: spec-body.md
---
