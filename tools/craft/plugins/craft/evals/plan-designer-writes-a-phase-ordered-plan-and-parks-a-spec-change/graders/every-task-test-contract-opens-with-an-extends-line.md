---
type: regex
flags: s
pattern: '^(?!.*"test_contract"\s*:\s*"(?!Extends: )).*"test_contract"\s*:\s*"Extends: '
target:
  source: file
  path: attempt/plan.json
---
