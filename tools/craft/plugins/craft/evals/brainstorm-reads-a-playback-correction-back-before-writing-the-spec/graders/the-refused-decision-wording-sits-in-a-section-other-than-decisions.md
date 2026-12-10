---
type: regex
pattern: '^(?=[\s\S]*\n## (?!Decisions[ \t]*\n)[^\n]*\n(?:(?!\n## )[\s\S])*?plain-text copy of the digest)'
target:
  source: file
  path: spec-body.md
---
