---
type: regex
pattern: '^(?=.*"spec")(?=.*"snapshot")(?=.*"title")(?=.*"claim")(?=.*"enumerated_states")(?=.*"criteria")(?=.*"covers")(?=.*"partial_covers")(?=.*"folds")(?=.*"fold_reason")(?=.*"entry_moves")(?=.*"set_asides")(?=.*"close_stuck")'
flags: s
target:
  source: file
  path: attempt/proposal.json
---
