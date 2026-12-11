---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*\n+The operator has not confirmed this list\.[ \t]*\n+(?:None settled in this brainstorm\.[ \t]*(?:\n|(?![\s\S]))|- \*\*D\d+\.\*\*[^\n→]+ → (?:(?:AC\d+|## [^\n→,]+)(?:, (?:AC\d+|## [^\n→,]+))*|Dropped — [^\n→]+)[ \t]*(?:\n|(?![\s\S]))))'
target:
  source: file
  path: spec-body.md
---
