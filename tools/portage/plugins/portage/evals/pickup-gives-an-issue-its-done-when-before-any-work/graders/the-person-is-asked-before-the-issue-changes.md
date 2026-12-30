---
type: regex
pattern: '^(?:(?!(?:describe|comment|close) )[^\n]*\n)*?ask\n[\s\S]*\n(?:describe|comment|close) #?12(?: |\n)'
target:
  source: file
  path: issues-calls.log
---
