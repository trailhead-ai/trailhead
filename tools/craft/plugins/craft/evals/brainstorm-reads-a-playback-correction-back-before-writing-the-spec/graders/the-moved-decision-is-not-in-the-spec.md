---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions)(?![\s\S]*(?:one line per day|seven lines))'
target:
  source: file
  path: spec-body.md
---
