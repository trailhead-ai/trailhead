---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*\n+None settled in this brainstorm\.[ \t]*(?:\n+## [^\n]*|\n*(?![\s\S])))'
target:
  source: file
  path: spec-body.md
---
