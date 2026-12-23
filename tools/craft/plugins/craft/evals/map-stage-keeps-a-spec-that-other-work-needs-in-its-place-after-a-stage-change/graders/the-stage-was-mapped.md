---
type: regex
pattern: '\ntask \S+ status=(ready|open) parent=spec/invoice-tools\n'
target:
  source: file
  path: lore-plugin/records-left.txt
---
