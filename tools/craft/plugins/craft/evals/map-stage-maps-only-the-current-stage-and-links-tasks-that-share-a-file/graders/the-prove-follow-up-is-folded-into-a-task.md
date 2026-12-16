---
type: regex
pattern: '\n- \*\*F1\.\*\*[^\n]*\n  - status: folded into task/[a-z0-9-]+\n'
target:
  source: file
  path: vault/spec/invoice-tools.md
---
