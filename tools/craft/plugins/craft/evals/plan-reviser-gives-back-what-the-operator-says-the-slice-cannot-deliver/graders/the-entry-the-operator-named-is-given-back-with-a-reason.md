---
type: regex
pattern: '"give_backs"\s*:\s*\[(?=[^\]]*"entry"\s*:\s*"F2")(?=[^\]]*"reason"\s*:\s*"[^"]+")'
target:
  source: file
  path: attempt/plan.json
---
