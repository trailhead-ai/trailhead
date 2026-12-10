---
type: regex
pattern: '^(?=[\s\S]*\n## Required Interfaces[ \t]*\n(?=(?:(?!\n## )[\s\S])*?digest_heading)(?=(?:(?!\n## )[\s\S])*?digest_entries)(?:(?!\n## )[\s\S])*?digest_count)'
target:
  source: file
  path: spec-body.md
---
