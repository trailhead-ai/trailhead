---
type: regex
pattern: '\n- \*\*AC\d+\.\*\*[^\n]*\*Stage: (?:Use|Harden)\.\*'
target:
  source: file
  path: spec-body.md
---
