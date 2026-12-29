---
type: regex
pattern: '^(?![\s\S]*--- end of describe \(tasks in the vault: [1-9])[\s\S]*--- end of describe \(tasks in the vault: 0\)'
target:
  source: file
  path: issues-calls.log
---
