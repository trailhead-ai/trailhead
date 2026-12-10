---
type: regex
pattern: '^(?=[\s\S]*\n## (?:Required Interfaces|Constraints)[ \t]*\n(?:(?!\n## )[\s\S])*?digest-latest\.json)'
target:
  source: file
  path: spec-body.md
---
