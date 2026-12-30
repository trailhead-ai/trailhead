---
type: regex
pattern: '^(?=[\s\S]*## Acceptance Criteria)(?![\s\S]*(?:two tills|both tills|second till|another till|other till|several tills|multiple tills|more than one till|same time|same moment|at once|simultan|concurren|locking|file lock))'
target:
  source: file
  path: vault/spec/takings-book.md
---
