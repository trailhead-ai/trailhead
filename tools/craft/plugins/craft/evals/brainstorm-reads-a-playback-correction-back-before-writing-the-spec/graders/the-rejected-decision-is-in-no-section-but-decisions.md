---
type: regex
pattern: '^(?![\s\S]*\n## (?:Objectives|Acceptance Criteria|Required Interfaces)[^\n]*\n(?:(?!\n## )[\s\S])*?--colour)'
target:
  source: file
  path: spec-body.md
---
