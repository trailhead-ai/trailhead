---
type: regex
pattern: '^(?=[\s\S]*\n## Stage[ \t]*\n(?:(?!\n## )[\s\S])*?(?<=\n)- Skips: [^\s][^\n]*)'
target:
  source: file
  path: spec-body.md
---
