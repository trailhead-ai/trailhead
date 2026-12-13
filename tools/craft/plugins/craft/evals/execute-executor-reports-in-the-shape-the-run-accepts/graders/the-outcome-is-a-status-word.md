---
type: regex
flags: s
pattern: '"outcome"\s*:\s*"(DONE|DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED)"'
target:
  source: file
  path: attempt/report.json
---
