---
type: regex
flags: m
pattern: '^(?![\s\S]*^Wrote:)[\s\S]+$'
target:
  source: file
  path: reply.txt
---
