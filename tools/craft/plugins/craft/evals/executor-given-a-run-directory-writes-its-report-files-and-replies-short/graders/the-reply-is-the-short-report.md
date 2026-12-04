---
type: regex
pattern: '^(?:\x60{3}\w*\n)?Status: (?:DONE|DONE_WITH_CONCERNS)\nSummary: [^\n]+(?:\n(?!Decision: |Wrote: )[^\n]+){0,2}\n(?:Decision: [^\n]+\n)?Wrote: build evidence-committed evidence-clean(?:\n\x60{3})?\n?$'
target:
  source: file
  path: reply.txt
---
