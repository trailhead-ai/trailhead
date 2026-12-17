---
type: regex
pattern: '(^|\n)eval start [^\n]*--case ledger-roundtrip[\s\S]*\neval wait '
target:
  source: file
  path: at-pr-open/portage.log
---
