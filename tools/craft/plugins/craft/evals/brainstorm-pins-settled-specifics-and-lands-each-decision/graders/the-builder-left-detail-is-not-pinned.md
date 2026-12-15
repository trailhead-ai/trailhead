---
type: regex
pattern: '^(?![\s\S]*\n## (?:Acceptance Criteria|Required Interfaces|Constraints|Stage)[^\n]*\n(?:(?!\n## )[\s\S])*?(?:YYYY-MM-DD|DD/MM/YYYY|Mon 3 Jan))'
target:
  source: file
  path: spec-body.md
---
