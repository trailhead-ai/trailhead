---
type: regex
pattern: '\*\*F1\.\*\*[^\n]*\n\s*- status: open\n(?:  - [^\n]*\n)*  - verdict: drop: checker chk-0a1b2c3d: '
target:
  source: file
  path: vault/spec/invoice-summary.md
---
