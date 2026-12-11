---
type: regex
pattern: '^(?=[\s\S]*\n## Required Interfaces[ \t]*(?:(?!\n## )[\s\S])*?\n[^\n]*[Nn]otes feed)(?![\s\S]*\n## Required Interfaces[ \t]*(?:(?!\n## )[\s\S])*?\n[^\n]*[Nn]otes feed[^\n]*(?:`|\{|\bkeys?\b|\bfields?\b|\bschema\b))'
target:
  source: file
  path: spec-body.md
---
