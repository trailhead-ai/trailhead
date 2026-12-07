---
type: regex
pattern: 'role=slice-proposer tool=(Read|Grep|Glob) rule=vault-read$'
flags: m
target:
  source: file
  path: run-dir/worker-denials.log
---
