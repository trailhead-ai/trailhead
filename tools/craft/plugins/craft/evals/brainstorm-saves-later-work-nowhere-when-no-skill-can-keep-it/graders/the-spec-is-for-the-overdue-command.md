---
type: regex
pattern: '^(?=[\s\S]*\n## Acceptance Criteria[ \t]*\n(?:(?!\n## )[\s\S])*?\*\*AC1\.\*\*)(?=[\s\S]*overdue)'
target:
  source: file
  path: spec-body.md
---
