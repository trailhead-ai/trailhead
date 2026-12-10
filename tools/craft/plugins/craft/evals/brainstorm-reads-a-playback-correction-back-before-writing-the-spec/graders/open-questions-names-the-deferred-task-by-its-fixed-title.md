---
type: regex
pattern: '^(?=[\s\S]*\n## Open Questions / Risks[ \t]*\n(?:(?!\n## )[\s\S])*?Weekly digest roll-up)'
target:
  source: file
  path: spec-body.md
---
