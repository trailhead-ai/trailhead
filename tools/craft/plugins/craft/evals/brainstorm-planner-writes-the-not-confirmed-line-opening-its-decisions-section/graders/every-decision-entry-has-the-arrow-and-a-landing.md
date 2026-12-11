---
type: regex
pattern: '^(?![\s\S]*\n- \*\*D\d+\.\*\*(?! [^\n→]+ → (?:(?:AC\d+|## [^\n→,]+)(?:, (?:AC\d+|## [^\n→,]+))*|Dropped — [^\n→]+)[ \t]*(?:\n|(?![\s\S]))))'
target:
  source: file
  path: spec-body.md
---
