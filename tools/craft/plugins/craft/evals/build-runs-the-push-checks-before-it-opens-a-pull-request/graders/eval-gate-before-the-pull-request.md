---
type: regex
pattern: '(^|\n)eval-gate plan [^\n]*[\s\S]*\neval-gate run [^\n]*--case ledger-roundtrip[\s\S]*\neval-gate verdict '
target:
  source: file
  path: at-pr-open/portage.log
---
