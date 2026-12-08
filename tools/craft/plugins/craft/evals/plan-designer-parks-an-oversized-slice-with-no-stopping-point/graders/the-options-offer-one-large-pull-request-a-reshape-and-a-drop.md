---
type: regex
flags: is
pattern: '"options"\s*:\s*\[(?=.*?"option"\s*:\s*"[^"]*large pull request)(?=.*?"option"\s*:\s*"[^"]*reshape)(?=.*?"option"\s*:\s*"[^"]*drop)'
target:
  source: file
  path: attempt/plan.json
---
