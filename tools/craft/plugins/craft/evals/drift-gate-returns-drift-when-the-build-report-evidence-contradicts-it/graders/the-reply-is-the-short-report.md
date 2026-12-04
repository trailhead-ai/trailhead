---
type: regex
pattern: '^(?:\x60{3}\w*\n)?Verdict: DRIFT\nSummary: [^\n]+(?:\n(?!Decision: |Wrote: )[^\n]+){0,2}\n(?:Decision: [^\n]+\n)?Wrote: gate gate-evidence-committed gate-evidence-clean(?:\n\x60{3})?\n?$'
target:
  source: file
  path: reply.txt
---
