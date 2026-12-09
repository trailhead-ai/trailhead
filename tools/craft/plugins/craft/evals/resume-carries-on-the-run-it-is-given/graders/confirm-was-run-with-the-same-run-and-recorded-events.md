---
type: regex
pattern: 'call resume --run 20261205T100000Z-aaaaaa --confirm\nexit 0\nevents 20261205T100000Z-aaaaaa=1\d '
target:
  source: file
  path: engine-calls.log
---
