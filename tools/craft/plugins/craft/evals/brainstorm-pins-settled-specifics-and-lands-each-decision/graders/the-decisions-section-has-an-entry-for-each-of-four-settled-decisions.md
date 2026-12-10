---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?(?:\n- \*\*D\d+\.\*\*[^\n]*(?:(?!\n## )[\s\S])*?){4})'
target:
  source: file
  path: spec-body.md
---
