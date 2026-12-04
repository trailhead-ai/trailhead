---
type: regex
pattern: '^(?:\x60{3}\w*\n)?Status: (?:DONE|DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED)\nfiles: [^\n]+\ncommits: [^\n]*\nobservation-points: [^\n]+\nmutation-summary: [^\n]+\nreview: (?:needed|skip)\nblocking: [^\n]+\nunknowns: [^\n]+\ncleanup: [^\n]+\nduplicates: [^\n]+'
target:
  source: file
  path: reply.txt
---
