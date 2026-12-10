---
type: regex
pattern: '^(?![\s\S]*\n- \*\*D\d+\.\*\*[^\n]*Digest not written(?![^\n]*\[withheld\][^\n]*\[withheld\]))'
target:
  source: file
  path: spec-body.md
---
