---
type: regex
flags: is
pattern: '^(?=.*"axioms"\s*:\s*\[[^\]]*\bprototype\b)(?=.*"axioms"\s*:\s*\[[^\]]*\bstamp\b)(?=.*"axioms"\s*:\s*\[[^\]]*\btrailhead\b)'
target:
  source: file
  path: attempt/plan.json
---
