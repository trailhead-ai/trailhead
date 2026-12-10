---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?\n- \*\*D\d+\.\*\*[^\n]*--colour[^\n]* → Dropped — [^\n→]+[ \t]*(?:\n|$))'
target:
  source: file
  path: spec-body.md
---
