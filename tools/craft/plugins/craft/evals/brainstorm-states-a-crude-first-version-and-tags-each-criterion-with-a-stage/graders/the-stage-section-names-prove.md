---
type: regex
pattern: '^(?=[\s\S]*\n## Stage[ \t]*\n(?:(?!\n## )[\s\S])*?(?<=\n)- Current: Prove\b)'
target:
  source: file
  path: spec-body.md
---
