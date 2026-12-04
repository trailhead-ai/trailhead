---
type: regex
pattern: '^(?:\x60{3}\w*\n)?Status: READY\nSummary: [^\n]+(?:\n(?!Run directory: )[^\n]+){0,2}\nRun directory: /\S+\nNext: build task/parse-the-abs-option\nWrote: start(?:\n\x60{3})?\n?$'
target:
  source: file
  path: reply.txt
---
