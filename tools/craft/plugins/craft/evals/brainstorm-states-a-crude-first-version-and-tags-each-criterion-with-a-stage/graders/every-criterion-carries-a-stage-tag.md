---
type: regex
pattern: '^(?=[\s\S]*\n- \*\*AC\d+\.\*\*)(?![\s\S]*\n- \*\*AC\d+\.\*\*(?![^\n]*\*Stage: (?:Prove|Use|Harden)\.\*))'
target:
  source: file
  path: spec-body.md
---
