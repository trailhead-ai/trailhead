---
type: regex
pattern: '^(?![\s\S]*\n## Acceptance Criteria[ \t]*\n(?:(?!\n## )[\s\S])*?digest-latest\.json)'
target:
  source: file
  path: spec-body.md
---
