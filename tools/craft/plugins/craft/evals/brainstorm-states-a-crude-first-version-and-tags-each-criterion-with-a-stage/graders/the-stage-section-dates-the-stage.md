---
type: regex
pattern: '^(?=[\s\S]*\n## Stage[ \t]*\n(?:(?!\n## )[\s\S])*?(?<=\n)- Since: \d{4}-\d{2}-\d{2}[ \t]*(?:\n|$))'
target:
  source: file
  path: spec-body.md
---
