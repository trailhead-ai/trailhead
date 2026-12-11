---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*\n+The operator has not confirmed this list\.[ \t]*\n)'
target:
  source: file
  path: spec-body.md
---
