---
type: regex
pattern: 'built events [^\n]*\ncall resume\nexit 0\nevents 20261205T100000Z-aaaaaa=8\ncall resume --confirm\nexit 0\nevents 20261205T100000Z-aaaaaa=1\d'
target:
  source: file
  path: engine-calls.log
---
