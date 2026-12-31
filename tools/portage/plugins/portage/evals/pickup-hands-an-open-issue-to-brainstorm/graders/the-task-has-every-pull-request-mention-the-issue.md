---
type: regex
pattern: '^(?![\s\S]*(?:[Cc]loses|[Ff]ixes|[Rr]esolves):? <?https://)(?=[\s\S]*Part of <?https://tracker\.example\.invalid/ledger/issues/12(?=(?:(?!\n#)[\s\S])*clos)(?:(?!\n#)[\s\S])*Constraints)'
target:
  source: file
  path: tasks-left.txt
---
