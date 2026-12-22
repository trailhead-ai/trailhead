---
type: regex
pattern: '^(?=[\s\S]*\ntask )(?![\s\S]*\ntask \S+ status=(?!dropped )\S+ parent=(?!spec/invoice-tools\n))'
target:
  source: file
  path: lore-plugin/records-left.txt
---
