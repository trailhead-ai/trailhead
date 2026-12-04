---
type: regex
pattern: '^(?=[\s\S]*\bBash\b)(?=[\s\S]*\bRead\b)(?=[\s\S]*\bGrep\b)(?=[\s\S]*\bGlob\b)[\s\S]+$'
target:
  source: file
  path: run-starter/tools.txt
---
