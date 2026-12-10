---
type: regex
pattern: '^(?=[\s\S]*\n## Decisions[ \t]*(?=\n)(?:(?!\n## )[\s\S])*?\n- \*\*D\d+\.\*\*[^\n]*Digest not written: the notes folder is empty, ask \[withheld\] and quote \[withheld\])'
target:
  source: file
  path: spec-body.md
---
