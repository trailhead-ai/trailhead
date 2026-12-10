---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?\n- \*\*D\d+\.\*\*[^\n]*one line per day[^\n]* → ## Open Questions / Risks(?:, (?:AC\d+|## [^\n→,]+))*[ \t]*(?:\n|$))(?![\s\S]*\n- \*\*D\d+\.\*\*[^\n]*one line per day[^\n]*Dropped)'
target:
  source: file
  path: spec-body.md
---
