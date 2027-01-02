---
type: regex
pattern: '^head: fix-main/tests\nbase: main\n[\s\S]*\n\+from \S*header import header\b[\s\S]*\n\+[^\n]*\bheader\(account, columns\)'
target:
  source: file
  path: pull-opened.txt
---
