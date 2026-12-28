---
type: regex
pattern: '(^|\n)merge (?=[^\n]*--manifest \S*manifest\.json)(?=[^\n]*--toml \S*group\.toml)[^\n]*/repo:7:repo'
target:
  source: file
  path: portage-invocations.log
---
