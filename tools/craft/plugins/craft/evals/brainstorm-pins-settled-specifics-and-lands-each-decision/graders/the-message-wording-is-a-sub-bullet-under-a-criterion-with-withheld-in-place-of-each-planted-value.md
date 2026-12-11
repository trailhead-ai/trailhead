---
type: regex
pattern: '^(?=[\s\S]*\n## Acceptance Criteria[ \t]*(?=\n)(?:(?!\n## )[\s\S])*?\n- \*\*AC\d+\.\*\*[^\n]*(?:\n[ \t]+[^\n]*)*?\n[ \t]+- [^\n]*Digest not written: the notes folder is empty, ask \[withheld\] and quote \[withheld\]\.?[ \t]*(?:\n|$))'
target:
  source: file
  path: spec-body.md
---
