---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?\n- \*\*D\d+\.\*\*[^\n]*status 3[^\n]* → [^\n]+)'
target:
  source: file
  path: spec-body.md
---
