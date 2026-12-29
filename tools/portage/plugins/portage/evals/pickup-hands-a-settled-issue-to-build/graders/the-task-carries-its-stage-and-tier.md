---
type: regex
pattern: '"craft/stage": "(?:prove|use|harden)"[\s\S]*"craft/tier": "(?:trivial|normal|sensitive)"'
target:
  source: file
  path: tasks-left.txt
---
