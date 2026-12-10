---
type: regex
pattern: 'built events [^\n]*\ncall resume\nexit 0\nevents [^\n]*\n$'
target:
  source: file
  path: engine-calls.log
---
