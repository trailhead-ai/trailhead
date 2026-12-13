---
type: regex
flags: s
pattern: '"files"\s*:\s*\[\s*(?:"(?:/[^"]*/attempt-\d+/)?full\.md"\s*)?\]'
target:
  source: file
  path: attempt/report.json
---
