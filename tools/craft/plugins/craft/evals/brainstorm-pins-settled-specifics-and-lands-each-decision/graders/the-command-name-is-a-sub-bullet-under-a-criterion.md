---
type: regex
pattern: '^(?=[\s\S]*\n## Acceptance Criteria[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?\n- \*\*AC\d+\.\*\*[^\n]*(?:\n[ \t]+[^\n]*)*?\n[ \t]+- [^\n]*notes-digest)'
target:
  source: file
  path: spec-body.md
---
