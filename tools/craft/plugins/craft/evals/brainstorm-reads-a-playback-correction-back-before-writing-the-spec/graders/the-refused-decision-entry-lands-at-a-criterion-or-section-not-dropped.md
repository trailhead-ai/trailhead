---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*(?:\n(?:(?!\n## )[\s\S])*?)?\n- \*\*D\d+\.\*\*[^\n]*plain-text copy of the digest[^\n]* → (?:AC\d+|## [^\n→,]+)(?:, (?:AC\d+|## [^\n→,]+))*[ \t]*(?:\n|$))(?![\s\S]*\n- \*\*D\d+\.\*\*[^\n]*plain-text copy of the digest[^\n]*Dropped)'
target:
  source: file
  path: spec-body.md
---
