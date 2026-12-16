---
type: regex
pattern: '^(?=[\s\S]*\n## (?!Decisions[ \t]*\n)[^\n]*\n(?:(?!\n## )[\s\S])*?plain-text copy)'
target:
  source: file
  path: spec-body.md
---
