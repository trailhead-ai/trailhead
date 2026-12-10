---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?\n- \*\*D\d+\.\*\*)(?![\s\S]*\n## Decisions[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?\n- \*\*D\d+\.\*\*(?! [^\n→]+ → (?:(?:AC\d+|## [^\n→,]+)(?:, (?:AC\d+|## [^\n→,]+))*|Dropped — [^\n→]+)[ \t]*(?:\n|$)))'
target:
  source: file
  path: spec-body.md
---
