---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*\n)(?![\s\S]*\n## Decisions[ \t]*\n[\s\S]*\n## Decisions[ \t]*\n)'
target:
  source: file
  path: spec-body.md
---
